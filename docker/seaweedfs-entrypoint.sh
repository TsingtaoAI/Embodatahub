#!/bin/sh
set -e

# 0. Validate required environment variables
if [ -z "$S3_ACCESS_KEY" ] || [ -z "$S3_SECRET_KEY" ]; then
  echo "ERROR: S3_ACCESS_KEY and S3_SECRET_KEY must be set"
  exit 1
fi

# 1. Create S3 Configuration
echo "Configuring SeaweedFS S3 API authentication..."
mkdir -p /etc/seaweedfs
cat <<EOF > /etc/seaweedfs/s3.json
{
  "roles": [
    {
      "name": "S3Access",
      "policies": [
        "UploadPolicy"
      ]
    }
  ],
  "policies": [
    {
      "name": "UploadPolicy",
      "document": "{\"Version\":\"2012-10-17\",\"Statement\":[{\"Effect\":\"Allow\",\"Action\":[\"s3:PutObject\",\"s3:AbortMultipartUpload\"],\"Resource\":[\"*\"]}]}"
    }
  ],
  "identities": [
    {
      "name": "rslstudio-backend",
      "credentials": [
        {
          "accessKey": "${S3_ACCESS_KEY}",
          "secretKey": "${S3_SECRET_KEY}"
        }
      ],
      "actions": [
        "Admin",
        "Read",
        "Write",
        "List",
        "Tagging",
        "sts:AssumeRole"
      ]
    }
  ]
}
EOF

# 1b. STS 签名密钥
# SeaweedFS 4.x 把 STS(AssumeRole) 从 s3.config 那套身份体系挪进了 advanced IAM:
# 启动时拿不到签名密钥, stsHandlers 就是 nil, 任何 AssumeRole 都直接 503
# "Service Unavailable" —— 而主站上传(temporaryAccess -> 取临时凭证)完全依赖它。
# signingKey 在 Go 里是 []byte, 所以 JSON 里必须是 base64, 明文串会让整个 IAM 配置加载失败。
# 注意别改用 security.toml 的 jwt.filer_signing.key: 那会同时打开 filer 的 JWT 鉴权,
# 把下面建 bucket 用的 filer HTTP 接口打成 401。
echo "Configuring SeaweedFS STS signing key..."
mkdir -p /data/iam
SIGNING_KEY_FILE=/data/iam/sts-signing.key
if [ ! -s "$SIGNING_KEY_FILE" ]; then
  head -c 32 /dev/urandom | base64 | tr -d '\n' > "$SIGNING_KEY_FILE"
  echo "-> generated a new STS signing key"
else
  echo "-> reusing the STS signing key on the data volume"
fi
cat <<EOF > /etc/seaweedfs/iam.json
{
  "sts": {
    "signingKey": "$(cat "$SIGNING_KEY_FILE")"
  }
}
EOF

# 2. Start SeaweedFS in the background
echo "Starting SeaweedFS server..."
mkdir -p /data
/usr/bin/weed server -dir=/data -s3 -s3.port=9000 -s3.config=/etc/seaweedfs/s3.json -s3.iam.config=/etc/seaweedfs/iam.json -ip.bind=0.0.0.0 -s3.ip.bind=0.0.0.0 -metricsPort=9324 -volume.max=0 &

# 3. Wait for the server to be actually ready (Healthcheck Loop)
echo "Waiting for SeaweedFS Master to startup..."
timeout=30
while ! curl -s http://127.0.0.1:9333/cluster/status > /dev/null; do
  if [ $timeout -le 0 ]; then echo "SeaweedFS Master failed to start"; exit 1; fi
  echo "SeaweedFS Master not ready yet, retrying..."
  sleep 1
  timeout=$((timeout - 1))
done

echo "Waiting for SeaweedFS S3 to startup..."
timeout=30
while ! curl -s http://127.0.0.1:9000/ > /dev/null; do
  if [ $timeout -le 0 ]; then echo "SeaweedFS S3 failed to start"; exit 1; fi
  echo "SeaweedFS S3 not ready yet, retrying..."
  sleep 1
  timeout=$((timeout - 1))
done

# 4. Create Buckets
echo "Creating buckets via Filer..."

create_bucket() {
  local bucket_name=$1
  echo "Creating bucket: ${bucket_name}"

  # Perform request, capture output and HTTP code
  local response
  response=$(curl -s -w "\n%{http_code}" -X POST "http://127.0.0.1:8888/buckets/${bucket_name}/")

  # Extract HTTP code (last line) and body
  local http_code=$(echo "$response" | tail -n1)
  local body=$(echo "$response" | sed '$d')

  if [ "$http_code" = "201" ] || [ "$http_code" = "200" ]; then
    echo "-> Bucket ${bucket_name} created successfully."
  elif [ "$http_code" = "409" ] || echo "$body" | grep -q 'already exists'; then
    echo "-> Bucket ${bucket_name} already exists."
  else
    echo "-> WARNING: Failed to create bucket ${bucket_name}. HTTP Status: ${http_code}. Response: $body"
  fi
}

# S3 Buckets are mounted as directories inside SeaweedFS's Filer under /buckets/
create_bucket "${S3_DATA_BUCKET_NAME:-data}"
create_bucket "${S3_DB_BUCKET_NAME:-dbdumps}"
create_bucket "${S3_ARTIFACTS_BUCKET_NAME:-action-artifacts}"

echo "Configuring Bucket TTL..."
# Apply a 90-day TTL to the action-artifacts bucket so all objects inside inherit it
echo "fs.configure -locationPrefix=/buckets/${S3_ARTIFACTS_BUCKET_NAME:-action-artifacts}/ -ttl=90d -apply" | /usr/bin/weed shell -master=127.0.0.1:9333 || true

echo "SeaweedFS is ready!"

# 5. Keep the container running
wait
