#!/usr/bin/env bash
# Install the standalone Holix binary and optionally run first-time setup.
#
#   curl -fsSL https://raw.githubusercontent.com/javded-itres/Holix/main/scripts/install-binary.sh | bash
#
# Skip the setup wizard:  HOLIX_SKIP_SETUP=1 bash install-binary.sh
# Install a chosen tag:   HOLIX_BIN_TAG=holix-bin-v1.1.23 bash install-binary.sh
set -euo pipefail

REPO="${HOLIX_REPO:-javded-itres/Holix}"
TAG="${HOLIX_BIN_TAG:-}"
SKIP_SETUP="${HOLIX_SKIP_SETUP:-}"
ROOT="${HOLIX_INSTALL_DIR:-${HOME}/.local/share/holix}"
BIN_DIR="${HOLIX_BIN_DIR:-${HOME}/.local/bin}"

info() { printf '\033[1;34mℹ\033[0m %s\n' "$*"; }
ok() { printf '\033[1;32m✓\033[0m %s\n' "$*"; }
warn() { printf '\033[1;33m⚠\033[0m %s\n' "$*"; }
err() { printf '\033[1;31m✗\033[0m %s\n' "$*" >&2; }

lang() {
  local raw="${HOLIX_BOOTSTRAP_LANG:-${LC_ALL:-${LANG:-}}}"
  raw="${raw%%.*}"
  raw="${raw%%_*}"
  raw="$(printf '%s' "$raw" | tr '[:upper:]' '[:lower:]')"
  if [[ "$raw" == "ru" ]]; then
    echo ru
  else
    echo en
  fi
}

say() {
  local key="$1"
  if [[ "$(lang)" == "ru" ]]; then
    case "$key" in
      title) echo "Установка Holix из бинарника" ;;
      need) echo "Нужны curl и tar." ;;
      lookup) echo "Ищу релиз на GitHub…" ;;
      missing) echo "Релиз с бинарником Holix не найден." ;;
      download) echo "Скачиваю" ;;
      installed) echo "Holix установлен" ;;
      path) echo "PATH записан. Откройте новый терминал или выполните:" ;;
      setup) echo "Настройка модели и Telegram (holix bootstrap)…" ;;
      skip) echo "Настройка пропущена. Запустите: holix bootstrap" ;;
      next) echo "Дальше: holix doctor && holix gateway start" ;;
    esac
  else
    case "$key" in
      title) echo "Installing the Holix binary" ;;
      need) echo "curl and tar are required." ;;
      lookup) echo "Looking up the GitHub release…" ;;
      missing) echo "No Holix binary release was found." ;;
      download) echo "Downloading" ;;
      installed) echo "Holix is installed" ;;
      path) echo "PATH updated. Open a new terminal or run:" ;;
      setup) echo "Setting up the model and Telegram (holix bootstrap)…" ;;
      skip) echo "Setup skipped. Run: holix bootstrap" ;;
      next) echo "Next: holix doctor && holix gateway start" ;;
    esac
  fi
}

asset_suffix() {
  local os arch
  os="$(uname -s)"
  arch="$(uname -m)"
  case "${os}-${arch}" in
    Darwin-arm64 | Darwin-aarch64) echo "macos-arm64.tar.gz" ;;
    Darwin-x86_64) echo "macos-x64.tar.gz" ;;
    Linux-x86_64 | Linux-amd64) echo "linux-x64.tar.gz" ;;
    Linux-aarch64 | Linux-arm64) echo "linux-arm64.tar.gz" ;;
    *)
      err "Unsupported system: ${os} ${arch}"
      exit 1
      ;;
  esac
}

require_tools() {
  command -v curl >/dev/null 2>&1 && command -v tar >/dev/null 2>&1 && return 0
  err "$(say need)"
  exit 1
}

release_url() {
  local suffix="$1" body urls
  body="$(curl -fsSL -H "Accept: application/vnd.github+json" -H "User-Agent: holix-install" \
    "https://api.github.com/repos/${REPO}/releases?per_page=30")"
  urls="$(printf '%s\n' "$body" | grep -o "https://github.com/${REPO}/releases/download/holix-bin-v[^\"]*" || true)"
  if [[ -n "$TAG" ]]; then
    urls="$(printf '%s\n' "$urls" | grep "/${TAG}/" || true)"
  fi
  printf '%s\n' "$urls" | grep -- "${suffix}$" | head -n 1
}

shell_rc() {
  case "$(uname -s)" in
    Darwin) printf '%s\n' "${HOME}/.zshrc" ;;
    *) printf '%s\n' "${HOME}/.bashrc" ;;
  esac
}

ensure_path() {
  local rc line
  line='export PATH="$HOME/.local/bin:$PATH"'
  rc="$(shell_rc)"
  if [[ -f "$rc" ]] && grep -q '.local/bin' "$rc" 2>/dev/null; then
    return 0
  fi
  touch "$rc"
  printf '\n# Holix\n%s\n' "$line" >>"$rc"
  info "$(say path)"
  printf '  source %s\n' "$rc"
}

main() {
  local suffix url tmp dest ver wrapper
  info "$(say title)"
  require_tools
  suffix="$(asset_suffix)"
  info "$(say lookup)"
  url="$(release_url "$suffix")"
  if [[ -z "$url" ]]; then
    err "$(say missing)"
    err "Expected an asset ending with ${suffix} on https://github.com/${REPO}/releases"
    exit 1
  fi
  ver="$(printf '%s\n' "$url" | sed -n 's/.*\/holix-\([0-9][^/]*\)-.*/\1/p')"
  [[ -n "$ver" ]] || ver="current"
  info "$(say download) ${url}"
  tmp="$(mktemp -d)"
  # RETURN keeps the local tmp visible; an EXIT trap runs after main returns.
  trap 'rm -rf "$tmp"' RETURN
  curl -fL --retry 3 -o "${tmp}/archive.tar.gz" "$url"
  tar -xzf "${tmp}/archive.tar.gz" -C "$tmp"
  if [[ ! -x "${tmp}/holix/holix" && ! -f "${tmp}/holix/holix.exe" ]]; then
    err "Archive does not contain holix/holix"
    exit 1
  fi
  dest="${ROOT}/${ver}"
  rm -rf "$dest"
  mkdir -p "$(dirname "$dest")" "$BIN_DIR"
  mv "${tmp}/holix" "$dest"
  chmod +x "${dest}/holix" 2>/dev/null || true
  if [[ "$(uname -s)" == "Darwin" ]]; then
    xattr -dr com.apple.quarantine "$dest" 2>/dev/null || true
  fi
  ln -sfn "$dest" "${ROOT}/current"
  wrapper="${BIN_DIR}/holix"
  cat >"$wrapper" <<EOF
#!/bin/sh
exec "${ROOT}/current/holix" "\$@"
EOF
  chmod +x "$wrapper"
  ensure_path
  export PATH="${BIN_DIR}:${PATH}"
  ok "$(say installed): ${wrapper}"
  "$wrapper" version
  # curl | bash has no stdin tty; bootstrap still needs the keyboard.
  if [[ "$SKIP_SETUP" == "1" ]]; then
    warn "$(say skip)"
  elif { exec 3</dev/tty; } 2>/dev/null; then
    info "$(say setup)"
    "$wrapper" bootstrap <&3 || warn "$(say skip)"
    exec 3<&-
  else
    warn "$(say skip)"
  fi
  ok "$(say next)"
}

main "$@"
