#!/usr/bin/env bash
# Deploy the Vouch service as one container behind the host's Traefik proxy, with a one-command rollback.
#
#   bash deploy/deploy.sh            build the current commit, start it, wait for /health, keep the old image for rollback
#   bash deploy/deploy.sh --undur    roll back to the image that ran before the last deploy
#   bash deploy/deploy.sh --status   show the running container, its image and health, and the rollback image
#
# Settings come from the environment (nothing host-specific is written in this repository):
#   AIH26_ENV_FILE    file with the service's secrets (API keys, presenter token); required to deploy
#   AIH26_HOST        public host name (default vouch.sasateguh.com)
#   AIH26_BUILD_CMD   image build command taking `docker build` arguments (default: docker build)
#   AIH26_NETWORK     Docker network shared with the reverse proxy; required to deploy
#   AIH26_HEALTH_WAIT seconds to wait for a healthy container before rolling back (default 90)
set -euo pipefail
cd "$(dirname "$0")/.."

NAME=aih26
IMAGE=aih26
HOLD=aih26-pegang-undur
ENTRY=2026-agentic-ai-hackathon-2026
HOST="${AIH26_HOST:-vouch.sasateguh.com}"
NETWORK="${AIH26_NETWORK:-}"
WAIT="${AIH26_HEALTH_WAIT:-90}"
read -r -a BUILD <<<"${AIH26_BUILD_CMD:-docker build}"

say() { printf 'deploy: %s\n' "$*"; }

health() { docker inspect -f '{{if .State.Health}}{{.State.Health.Status}}{{else}}{{.State.Status}}{{end}}' "$1" 2>/dev/null || echo missing; }

status() {
  if docker inspect "$NAME" >/dev/null 2>&1; then
    say "running: $(docker inspect -f '{{.Config.Image}}' "$NAME") health=$(health "$NAME")"
  else
    say "running: none"
  fi
  if docker inspect "$HOLD" >/dev/null 2>&1; then
    say "rollback image: $(docker inspect -f '{{.Config.Image}}' "$HOLD") (held by stopped container $HOLD)"
  else
    say "rollback image: none"
  fi
  [ -f deploy/CURRENT_TAG ] && say "last deployed tag: $(cat deploy/CURRENT_TAG)"
  return 0
}

start() {  # start <image>
  local image="$1"
  : "${AIH26_ENV_FILE:?set AIH26_ENV_FILE to the file holding the service secrets}"
  : "${NETWORK:?set AIH26_NETWORK to the Docker network the reverse proxy uses}"
  docker rm -f "$NAME" >/dev/null 2>&1 || true
  docker run -d --name "$NAME" --restart unless-stopped \
    --network "$NETWORK" \
    --env-file "$AIH26_ENV_FILE" \
    --memory 768m --cpus 1.0 \
    --tmpfs /tmp \
    --label "entri=$ENTRY" \
    --label traefik.enable=true \
    --label "traefik.docker.network=$NETWORK" \
    --label "traefik.http.routers.$NAME-http.entrypoints=http" \
    --label "traefik.http.routers.$NAME-http.rule=Host(\`$HOST\`)" \
    --label "traefik.http.routers.$NAME-http.middlewares=$NAME-redirect" \
    --label "traefik.http.middlewares.$NAME-redirect.redirectscheme.scheme=https" \
    --label "traefik.http.middlewares.$NAME-redirect.redirectscheme.permanent=true" \
    --label "traefik.http.routers.$NAME.entrypoints=https" \
    --label "traefik.http.routers.$NAME.rule=Host(\`$HOST\`)" \
    --label "traefik.http.routers.$NAME.tls=true" \
    --label "traefik.http.routers.$NAME.tls.certresolver=letsencrypt" \
    --label "traefik.http.routers.$NAME.service=$NAME" \
    --label "traefik.http.services.$NAME.loadbalancer.server.port=8080" \
    "$image" >/dev/null
}

wait_healthy() {
  local i
  for ((i = 0; i < WAIT; i += 3)); do
    case "$(health "$NAME")" in
      healthy) return 0 ;;
      exited | dead | missing) return 1 ;;
    esac
    sleep 3
  done
  return 1
}

hold() {  # keep <image> alive as the rollback target: a stopped container pins it against image pruning
  local image="$1"
  docker tag "$image" "$IMAGE:undur"
  docker rm -f "$HOLD" >/dev/null 2>&1 || true
  docker create --name "$HOLD" --network none --restart no --label "entri=$ENTRY" "$IMAGE:undur" >/dev/null
}

rollback() {
  docker inspect "$IMAGE:undur" >/dev/null 2>&1 || { say "no rollback image"; exit 1; }
  local current=""
  current=$(docker inspect -f '{{.Config.Image}}' "$NAME" 2>/dev/null || true)
  say "rolling back to $(docker inspect -f '{{index .RepoTags 0}}' "$IMAGE:undur") (was ${current:-none})"
  start "$IMAGE:undur"
  if wait_healthy; then say "rollback healthy"; else say "rollback NOT healthy"; exit 1; fi
}

deploy() {
  local sha tag previous=""
  sha=$(git rev-parse --short=12 HEAD)
  [ -z "$(git status --porcelain)" ] || say "warning: working tree has uncommitted changes; the image is built from them"
  tag="$IMAGE:$sha"
  say "building $tag"
  "${BUILD[@]}" -f deploy/Dockerfile -t "$tag" .
  previous=$(docker inspect -f '{{.Config.Image}}' "$NAME" 2>/dev/null || true)
  if [ -n "$previous" ] && [ "$previous" != "$tag" ]; then
    hold "$previous"
    say "rollback target: $previous"
  fi
  start "$tag"
  if wait_healthy; then
    echo "$sha" >deploy/CURRENT_TAG
    say "healthy: $tag on https://$HOST"
  else
    say "$tag did not become healthy within ${WAIT}s"
    docker logs --tail 30 "$NAME" 2>&1 | sed 's/^/  | /' || true
    if [ -n "$previous" ] && [ "$previous" != "$tag" ]; then rollback; fi
    exit 1
  fi
}

case "${1:-}" in
  --status) status ;;
  --undur) rollback ;;
  "") deploy ;;
  *) echo "usage: $0 [--undur|--status]" >&2; exit 2 ;;
esac
