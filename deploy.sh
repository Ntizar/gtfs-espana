#!/usr/bin/env bash
# Publica el visor en GitHub Pages (rama main, raíz).
set -euo pipefail
cd "$(dirname "$0")"
set -a; . "$HOME/.hermes/.env"; set +a
T="${GITHUB_TOKEN:-$GH_TOKEN}"

git init -q 2>/dev/null || true
git add -A
git -c user.name="Mastermind" -c user.email="bot@mastermind.local" commit -qm "GTFS España: visor PMTiles del NAP" || true

if ! git remote get-url origin >/dev/null 2>&1; then
  curl -s -X POST -H "Authorization: Bearer $T" -H "Accept: application/vnd.github+json" \
    https://api.github.com/user/repos -d '{"name":"gtfs-espana","description":"GTFS de España (NAP) en PMTiles y MapLibre","private":false,"has_issues":false,"has_wiki":false}' >/dev/null
  git remote add origin "https://x-access-token:$T@github.com/Ntizar/gtfs-espana.git"
fi
git branch -M main
git push -q -u origin main

curl -s -X POST -H "Authorization: Bearer $T" -H "Accept: application/vnd.github+json" \
  "https://api.github.com/repos/Ntizar/gtfs-espana/pages" \
  -d '{"source":{"branch":"main","path":"/"}}' >/dev/null || \
curl -s -X PUT -H "Authorization: Bearer $T" -H "Accept: application/vnd.github+json" \
  "https://api.github.com/repos/Ntizar/gtfs-espana/pages" \
  -d '{"source":{"branch":"main","path":"/"}}' >/dev/null
echo "https://ntizar.github.io/gtfs-espana/"
