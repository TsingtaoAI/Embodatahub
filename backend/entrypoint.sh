#!/bin/sh
if [ "$DEVBUILD" = "true" ]; then
  echo "Development Build"
  npm run gen:docs /app/docs/development/api/generated &
  # start:dev is intentionally blocked in package.json on the release host.
  # The dev container must invoke Nest directly so the API actually listens.
  # Compose restarts this service after syncing API sources. Nest's internal
  # watcher tries to kill child processes with `ps`, which is not installed in
  # the slim dev image and leaves the API dead after a rebuild.
  pnpm exec nest start &
  sleep 10

  # Only try to access packages/seed in development where the volume is mounted
  cd ../packages/backend-common || echo "Could not find backend-common, skipping seed"

  if [ "$SEED" = "true" ]; then
    echo "Seeding Database"
    pnpm seed:run
  else
    echo "Not Seeding Database"
  fi

  echo "----------------------------------------"
  echo "Backend API ready on http://localhost:3000"
  echo "----------------------------------------"

else
  echo "Production Build"
  node dist/main.js &
fi

tail -f /dev/null
