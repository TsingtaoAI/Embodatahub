import os
from pathlib import Path
from urllib.request import Request, urlopen


# 默认使用 hf-mirror（国内可访问）；如需官方源，可设环境变量 HF_ENDPOINT
_HF = os.environ.get("HF_ENDPOINT", "https://hf-mirror.com")
REPOSITORY = f"{_HF}/datasets/lerobot/pusht/resolve/main"
# hf-mirror 拒绝 Python-urllib 默认 UA（403），显式声明一个普通客户端 UA。
_USER_AGENT = "robot-data-studio-sample-downloader"
FILES = (
    "meta/info.json",
    "meta/stats.json",
    "meta/tasks.parquet",
    "meta/episodes/chunk-000/file-000.parquet",
    "data/chunk-000/file-000.parquet",
    "videos/observation.image/chunk-000/file-000.mp4",
)


def main() -> None:
    destination = Path("data/samples/lerobot-pusht")
    for relative_path in FILES:
        output = destination / relative_path
        if output.is_file():
            print(f"exists   {output}")
            continue
        output.parent.mkdir(parents=True, exist_ok=True)
        print(f"download {relative_path}")
        with urlopen(
            Request(f"{REPOSITORY}/{relative_path}", headers={"User-Agent": _USER_AGENT})
        ) as response:
            output.write_bytes(response.read())
    print(f"LeRobot sample ready: {destination.resolve()}")


if __name__ == "__main__":
    main()
