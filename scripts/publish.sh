#!/usr/bin/env bash
# Build the three images and push them to GHCR (ghcr.io/darkestabed/musicman-*).
#   scripts/publish.sh [TAG]            TAG defaults to the short commit; also pushes :latest
#   scripts/publish.sh --dry-run [TAG]  builds and tags, pushes nothing
# Log in first with a token that has write:packages: docker login ghcr.io -u DarkestAbed
set -euo pipefail
cd "$(dirname "$0")/.."
REGISTRY=ghcr.io/darkestabed   # GHCR names must be lowercase
SOURCE=https://github.com/DarkestAbed/musicman
push=1
[ "${1:-}" = "--dry-run" ] && { push=0; shift; }
if [ "$push" -eq 1 ] && [ -n "$(git status --porcelain)" ]; then
  echo "Refusing to publish uncommitted changes: commit or stash them, so the tag names code that is in git." >&2
  exit 1
fi
revision=$(git rev-parse HEAD)
tag="${1:-$(git rev-parse --short HEAD)}"
for svc in data business presentation; do
  image="$REGISTRY/musicman-$svc"
  docker build -f "services/$svc/Dockerfile" -t "$image:$tag" -t "$image:latest" \
    --label "org.opencontainers.image.source=$SOURCE" \
    --label "org.opencontainers.image.revision=$revision" \
    --label "org.opencontainers.image.version=$tag" .
done
if [ "$push" -eq 0 ]; then
  echo "Dry run: built $REGISTRY/musicman-{data,business,presentation}:$tag, pushed nothing."
  exit 0
fi
for svc in data business presentation; do
  docker push "$REGISTRY/musicman-$svc:$tag"
  [ "$tag" = latest ] || docker push "$REGISTRY/musicman-$svc:latest"
done
echo "Published $REGISTRY/musicman-{data,business,presentation}:$tag (and :latest)."
