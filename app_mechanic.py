#!/usr/bin/env python3
import os
import sys
import json
import hashlib
import plistlib
import re
import subprocess
import urllib.request
import webbrowser
import socket
import platform
from datetime import datetime
from http.server import BaseHTTPRequestHandler, HTTPServer
import socketserver
import threading
import ssl
import time

# Ensure Homebrew, ~/.local/bin, and keg-only / version-managed Node bins are in the PATH for bundled apps
import glob as _glob

def _discover_extra_bin_dirs():
    dirs = [
        "/opt/homebrew/bin",
        "/usr/local/bin",
        os.path.expanduser("~/.local/bin"),
    ]
    for pattern in [
        "/opt/homebrew/opt/node*/bin",
        "/usr/local/opt/node*/bin",
        os.path.expanduser("~/.nvm/versions/node/*/bin"),
        os.path.expanduser("~/.volta/bin"),
        os.path.expanduser("~/.fnm/current/bin"),
        os.path.expanduser("~/.asdf/shims"),
        os.path.expanduser("~/.local/share/mise/shims"),
    ]:
        dirs.extend(sorted(_glob.glob(pattern), reverse=True))
    return dirs

def build_augmented_path(existing_path, extra_dirs):
    """Prepend existing directories from extra_dirs in priority order without reversing them."""
    existing_parts = [p for p in (existing_path or "").split(os.pathsep) if p]
    seen = set(existing_parts)
    prefix = []
    for d in extra_dirs:
        if d and d not in seen and os.path.isdir(d):
            prefix.append(d)
            seen.add(d)
    return os.pathsep.join(prefix + existing_parts)

def clean_subprocess_env(base_env=None):
    """Return a subprocess env without py2app bundle Python variables that break external Python tools."""
    env = dict(os.environ if base_env is None else base_env)
    for var in ("PYTHONPATH", "PYTHONHOME", "RESOURCEPATH"):
        env.pop(var, None)
    return env

os.environ["PATH"] = build_augmented_path(os.environ.get("PATH", ""), _discover_extra_bin_dirs())

def get_node_bin_dirs():
    """Return directories containing a runnable `node` binary, preferring Homebrew/system installs."""
    candidates = [
        "/opt/homebrew/bin",
        "/usr/local/bin",
    ]
    for pattern in [
        "/opt/homebrew/opt/node*/bin",
        "/usr/local/opt/node*/bin",
        os.path.expanduser("~/.nvm/versions/node/*/bin"),
        os.path.expanduser("~/.volta/bin"),
        os.path.expanduser("~/.fnm/current/bin"),
    ]:
        candidates.extend(sorted(_glob.glob(pattern), reverse=True))
    candidates.append(os.path.expanduser("~/.local/bin"))
    valid_dirs = []
    for d in candidates:
        node_path = os.path.join(d, "node")
        try:
            if os.path.exists(node_path) and os.access(node_path, os.X_OK):
                if d not in valid_dirs:
                    valid_dirs.append(d)
        except OSError:
            pass
    return valid_dirs

def wrap_cli_cmd_with_node_path(cmd):
    """Ensure Terminal commands that invoke npm/node/npx can find `node` even when node@XX is keg-only."""
    node_dirs = get_node_bin_dirs()
    if not node_dirs:
        return cmd
    path_prefix = ":".join(node_dirs)
    return f'export PATH="{path_prefix}:$PATH"; {cmd}'

# Global cache of the last scan data
cached_scan_data = []
last_scan_time = ""
is_scanning = False
scan_lock = threading.Lock()

HISTORY_DIR = os.path.expanduser("~/Library/Application Support/AppMechanic")
APP_VERSION = "0.6.11"
HISTORY_FILE = os.path.join(HISTORY_DIR, "history.json")
LICENSE_FILE = os.path.join(HISTORY_DIR, "license.json")
GUMROAD_PRODUCT_ID = "iM_J0YmI3uSqvclJ7I3uFQ=="

RETIRED_DEVELOPMENT_KEY_HASH = "14197a5cc2fdd7254604a791eae2e02bd3e23a448230367ce249fe3192b94b12"

def is_pro_unlocked():
    try:
        with open(LICENSE_FILE) as f:
            data = json.load(f)
        if not isinstance(data, dict) or data.get("valid") is not True:
            return False
        key = data.get("key")
        if not isinstance(key, str) or not key:
            return False
        # Older builds persisted a development override in the same format as purchases.
        return hashlib.sha256(key.encode()).hexdigest() != RETIRED_DEVELOPMENT_KEY_HASH
    except (OSError, ValueError):
        return False

USAGE_FILE = os.path.join(HISTORY_DIR, "usage.json")

def check_and_increment_scan_usage():
    # Returns True if they are allowed to scan, False if limit reached
    if is_pro_unlocked():
        return True
        
    usage = {"scan_count": 0}
    if os.path.exists(USAGE_FILE):
        try:
            with open(USAGE_FILE, 'r') as f:
                usage = json.load(f)
        except:
            pass
            
    if usage.get("scan_count", 0) >= 5:
        return False
        
    usage["scan_count"] = usage.get("scan_count", 0) + 1
    try:
        with open(USAGE_FILE, 'w') as f:
            json.dump(usage, f)
    except:
        pass
    return True
def load_history():
    if os.path.exists(HISTORY_FILE):
        try:
            with open(HISTORY_FILE, 'r') as f:
                data = json.load(f)
                return data[-10:] if isinstance(data, list) else []
        except:
            pass
    return []

def save_history(entry):
    os.makedirs(HISTORY_DIR, exist_ok=True)
    history = load_history()
    history.append(entry)
    history = history[-10:]
    try:
        with open(HISTORY_FILE, 'w') as f:
            json.dump(history, f)
    except Exception as e:
        print(f"Failed to save history: {e}")

def catalog_tls_context():
    context = ssl.create_default_context()
    # Bundled Python can lack OpenSSL's build-time CA path. macOS supplies this bundle.
    if sys.platform == "darwin" and os.path.isfile("/etc/ssl/cert.pem"):
        context.load_verify_locations(cafile="/etc/ssl/cert.pem")
    return context

def fetch_brew_casks():
    print("Fetching Homebrew Cask database...")
    url = "https://formulae.brew.sh/api/cask.json"
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    
    ctx = catalog_tls_context()
    
    try:
        with urllib.request.urlopen(req, timeout=10, context=ctx) as resp:
            return json.loads(resp.read().decode())
    except Exception as e:
        print(f"Warning: Could not fetch Homebrew Cask database: {e}")
        return []

def get_mas_outdated():
    print("Checking Mac App Store updates...")
    try:
        res = subprocess.run(["mas", "outdated"], capture_output=True, text=True, timeout=30)
        if res.returncode == 0:
            outdated = {}
            for line in res.stdout.strip().split("\n"):
                if not line:
                    continue
                match = re.match(r'^(\d+)\s+(.*?)\s+\(([\d\.]+)\s+->\s+([\d\.]+)\)$', line.strip())
                if not match:
                    return None
                app_id, name, inst_v, late_v = match.groups()
                outdated[name.lower()] = {
                    "installed": inst_v,
                    "latest": late_v,
                    "id": app_id
                }
            return outdated
    except FileNotFoundError:
        print("Note: 'mas' command line tool not found. Skipping App Store CLI checks.")
    except Exception as e:
        print(f"Warning: Failed checking mas updates: {e}")
    return None

def get_mas_installed():
    try:
        res = subprocess.run(["mas", "list"], capture_output=True, text=True, timeout=30)
        if res.returncode == 0:
            installed = {}
            for line in res.stdout.strip().split("\n"):
                if not line:
                    continue
                match = re.match(r'^\s*(\d+)\s+(.*?)\s+\((.*?)\)$', line.strip())
                if match:
                    app_id, name, version = match.groups()
                    if app_id != "0":
                        installed[name.lower()] = app_id
            return installed
    except FileNotFoundError:
        pass
    except Exception as e:
        print(f"Warning: Failed checking mas list: {e}")
    return {}

def drive_rollout_unverified(name, bundle_id, installed, catalog):
    return (name.lower() == "google drive" or bundle_id == "com.google.drivefs") and (
        bool(installed and catalog) and catalog > installed and catalog[0] - installed[0] <= 1
    )

def google_earth_rollout_unverified(name, bundle_id, installed, catalog, install_method="Manual / OS"):
    if install_method == "Homebrew":
        return False
    is_earth = (
        (name or "").lower() == "google earth pro"
        or (bundle_id or "").lower() == "com.google.googleearthpro"
    )
    return (
        is_earth
        and len(installed) >= 3
        and len(catalog) >= 3
        and installed[:3] == catalog[:3]
        and catalog > installed
    )

def _parse_semver_triplet(ver_str):
    if not ver_str:
        return None
    m = re.match(r'^v?(\d+)(?:\.(\d+))?(?:\.(\d+))?', str(ver_str).strip())
    if not m:
        return None
    return (int(m.group(1)), int(m.group(2) or 0), int(m.group(3) or 0))

def _parse_range_parts(raw):
    s = raw.strip().lstrip("vV")
    if s in ("*", "x", "X", ""):
        return ()
    # Strip prerelease/build metadata for numeric engine comparison
    s = re.split(r'[-+]', s, maxsplit=1)[0]
    parts = s.split(".")
    nums = []
    for p in parts[:3]:
        if p in ("*", "x", "X", ""):
            break
        if not p.isdigit():
            return None
        nums.append(int(p))
    return tuple(nums)

def _match_semver_comparator(ver, token):
    tok = token.strip()
    if not tok or tok in ("*", "x", "X"):
        return True
    m = re.match(r'^(>=|<=|>|<|\^|~|=)?\s*(.+)$', tok)
    if not m:
        return None
    op = m.group(1) or "="
    parts = _parse_range_parts(m.group(2))
    if parts is None:
        return None
    if not parts:
        return True
    major = parts[0]
    minor = parts[1] if len(parts) > 1 else None
    patch = parts[2] if len(parts) > 2 else None
    lower = (major, minor or 0, patch or 0)

    if op == ">=":
        return ver >= lower
    if op == ">":
        if len(parts) == 3:
            return ver > lower
        if len(parts) == 2:
            return ver >= (major, minor + 1, 0)
        return ver >= (major + 1, 0, 0)
    if op == "<=":
        if len(parts) == 3:
            return ver <= lower
        if len(parts) == 2:
            return ver < (major, minor + 1, 0)
        return ver < (major + 1, 0, 0)
    if op == "<":
        return ver < lower
    if op == "^":
        if major > 0:
            upper = (major + 1, 0, 0)
        elif minor is not None and minor > 0:
            upper = (0, minor + 1, 0)
        elif patch is not None:
            upper = (0, 0, patch + 1)
        else:
            upper = (1, 0, 0)
        return lower <= ver < upper
    if op == "~":
        if minor is not None:
            upper = (major, minor + 1, 0)
        else:
            upper = (major + 1, 0, 0)
        return lower <= ver < upper
    # Exact or x-range (=)
    if len(parts) == 3:
        return ver == lower
    if len(parts) == 2:
        return lower <= ver < (major, minor + 1, 0)
    return lower <= ver < (major + 1, 0, 0)

def satisfies_node_engine(node_version, engine_range):
    """Return True if node_version satisfies an npm engines.node semver range (fails open on unparseable inputs)."""
    ver = _parse_semver_triplet(node_version)
    if not ver or not engine_range or not str(engine_range).strip():
        return True
    clauses = [c.strip() for c in str(engine_range).split("||") if c.strip()]
    if not clauses:
        return True
    any_parsed = False
    for clause in clauses:
        # Convert hyphen ranges ("18.0.0 - 22.x") into comparator pairs
        clause_norm = re.sub(r'(\S+)\s+-\s+(\S+)', r'>=\1 <=\2', clause)
        # Attach space-separated operators (">= 24.0.0" -> ">=24.0.0")
        clause_norm = re.sub(r'(>=|<=|>|<|\^|~|=)\s+', r'\1', clause_norm)
        tokens = clause_norm.split()
        if not tokens:
            continue
        clause_ok = True
        clause_parsed = False
        for tok in tokens:
            res = _match_semver_comparator(ver, tok)
            if res is None:
                clause_ok = None
                break
            clause_parsed = True
            if not res:
                clause_ok = False
                break
        if clause_parsed:
            any_parsed = True
        if clause_ok is True:
            return True
    return not any_parsed

def build_npm_update_cmd(app_name):
    return f"npm install -g {app_name}@latest"

def get_node_version_for_npm(npm_bin, env=None):
    candidates = []
    if npm_bin and npm_bin != "npm":
        candidates.append(os.path.join(os.path.dirname(npm_bin), "node"))
        try:
            real_dir = os.path.dirname(os.path.realpath(npm_bin))
            cand = os.path.join(real_dir, "node")
            if cand not in candidates:
                candidates.append(cand)
        except OSError:
            pass
    candidates.append("node")
    for node_bin in candidates:
        try:
            if node_bin != "node" and not (os.path.exists(node_bin) and os.access(node_bin, os.X_OK)):
                continue
            res = subprocess.run([node_bin, "--version"], capture_output=True, text=True, timeout=5, env=env)
            if res.returncode == 0 and res.stdout.strip():
                return res.stdout.strip()
        except Exception:
            continue
    return ""

def get_npm_package_node_engine(npm_bin, pkg_name, pkg_version, env=None):
    try:
        res = subprocess.run(
            [npm_bin, "view", f"{pkg_name}@{pkg_version}", "engines.node", "--json"],
            capture_output=True,
            text=True,
            timeout=10,
            env=env,
        )
        if res.returncode == 0 and res.stdout.strip():
            parsed = json.loads(res.stdout)
            if isinstance(parsed, str):
                return parsed.strip()
    except Exception:
        pass
    return ""

def different_same_day_build(name, bundle_id, installed, catalog):
    return (name.lower() == "chatgpt" or bundle_id == "com.openai.codex") and (
        len(installed) >= 2 and len(catalog) >= 2 and installed[:2] == catalog[:2] and catalog > installed
    )

def parse_version(v):
    if not v:
        return []
    s = v.strip()
    m = re.search(r'^\d+(\.\d+)+', s)
    if m:
        nums = [int(p) for p in m.group(0).split('.')]
        rest = s[m.end():]
        pre = re.search(r'^-(?:alpha|beta|rc|pre)[._-]?(\d+)', rest, re.IGNORECASE)
        if pre:
            nums.append(int(pre.group(1)))
        return nums
    # Support single-integer or prefixed build versions like "Build 4215", "4215", or "v0.21.2"
    m2 = re.search(r'^(?:build\s+|v)?(\d+(?:\.\d+)*)\b', s, re.IGNORECASE)
    if m2:
        return [int(p) for p in m2.group(1).split('.')]
    return []

def find_npm_pkg_version(pkg_name):
    """Return the highest installed version of an npm package across global node_modules directories."""
    candidates = [
        f"/opt/homebrew/lib/node_modules/{pkg_name}/package.json",
        f"/usr/local/lib/node_modules/{pkg_name}/package.json",
    ]
    for pattern in [
        f"/opt/homebrew/opt/node*/lib/node_modules/{pkg_name}/package.json",
        f"/usr/local/opt/node*/lib/node_modules/{pkg_name}/package.json",
        os.path.expanduser(f"~/.nvm/versions/node/*/lib/node_modules/{pkg_name}/package.json"),
    ]:
        candidates.extend(sorted(_glob.glob(pattern), reverse=True))
    best_ver = None
    best_tuple = []
    for p in candidates:
        if os.path.exists(p):
            try:
                with open(p, "r") as f:
                    v = str(json.load(f).get("version", "")).strip()
                vt = parse_version(v)
                if v and (not best_ver or (vt and vt > best_tuple)):
                    best_ver = v
                    best_tuple = vt
            except Exception:
                pass
    return best_ver

def find_cli_bin(bin_names):
    import shutil
    if isinstance(bin_names, str):
        bin_names = [bin_names]
    local_bin = os.path.expanduser("~/.local/bin")
    search_dirs = [
        local_bin,
    ]
    # Prefer keg-only/version-managed Node bin dirs (e.g. /opt/homebrew/opt/node@24/bin)
    # ahead of /opt/homebrew/bin so global npm updates are picked up immediately even if an older
    # symlink remains in /opt/homebrew/bin.
    search_dirs.extend(get_node_bin_dirs())
    search_dirs.extend([
        "/opt/homebrew/bin",
        "/usr/local/bin",
        os.path.expanduser("~/.bun/bin"),
        os.path.expanduser("~/.cargo/bin"),
        os.path.expanduser("~/go/bin"),
        os.path.expanduser("~/.opencode/bin"),
        os.path.expanduser("~/.amp/bin"),
        os.path.expanduser("~/.kimi/bin"),
        os.path.expanduser("~/.grok/bin"),
    ])
    for bname in bin_names:
        for d in search_dirs:
            cand = os.path.join(d, bname)
            try:
                if os.path.exists(cand) and os.access(cand, os.X_OK):
                    return bname, cand
            except OSError:
                pass
        w = shutil.which(bname)
        if w:
            return bname, w
    return None, None

def get_installed_casks():
    try:
        res = subprocess.run(["brew", "list", "--cask"], capture_output=True, text=True, timeout=10)
        if res.returncode == 0:
            return set(res.stdout.strip().split('\n'))
    except Exception:
        pass
    return set()

def get_npm_tools():
    print("Checking NPM tools...")
    tools = []
    seen = set()
    npm_bins = []
    for nd in get_node_bin_dirs():
        cand_npm = os.path.join(nd, "npm")
        if cand_npm not in npm_bins:
            npm_bins.append(cand_npm)
    for fallback_npm in ["/opt/homebrew/bin/npm", "/usr/local/bin/npm", os.path.expanduser("~/.local/bin/npm"), "npm"]:
        if fallback_npm not in npm_bins:
            npm_bins.append(fallback_npm)
    checked_bins = set()
    for npm_bin in npm_bins:
        try:
            real_bin = os.path.realpath(npm_bin) if os.path.exists(npm_bin) else npm_bin
        except OSError:
            continue
        if real_bin in checked_bins:
            continue
        try:
            if npm_bin != "npm" and not os.path.exists(npm_bin):
                continue
        except OSError:
            continue
        checked_bins.add(real_bin)
        try:
            npm_env = os.environ.copy()
            if npm_bin != "npm":
                bin_dir = os.path.dirname(npm_bin)
                if bin_dir:
                    npm_env["PATH"] = bin_dir + os.pathsep + npm_env.get("PATH", "")
            ls_res = subprocess.run([npm_bin, "ls", "-g", "--depth=0", "--json"], capture_output=True, text=True, timeout=15, env=npm_env)
            outdated_res = subprocess.run([npm_bin, "outdated", "-g", "--json"], capture_output=True, text=True, timeout=15, env=npm_env)
            active_node_ver = get_node_version_for_npm(npm_bin, env=npm_env)
            
            installed = {}
            if ls_res.returncode in [0, 1]:
                try:
                    ls_data = json.loads(ls_res.stdout)
                    dependencies = ls_data.get("dependencies", {})
                    for name, info in dependencies.items():
                        installed[name] = info.get("version", "Unknown")
                except:
                    pass
                    
            outdated = {}
            if outdated_res.returncode in [0, 1]:
                try:
                    outdated_data = json.loads(outdated_res.stdout)
                    for name, info in outdated_data.items():
                        outdated[name] = info
                except:
                    pass
                    
            for name, version in installed.items():
                if name in ("npm", "corepack") or name in seen:
                    continue
                seen.add(name)
                latest = version
                status = "up_to_date"
                source = "NPM Global"
                if name in outdated:
                    candidate_latest = outdated[name].get("latest", version)
                    p_inst = parse_version(version)
                    p_late = parse_version(candidate_latest)
                    if candidate_latest != version and (not p_inst or not p_late or p_late > p_inst):
                        latest = candidate_latest
                        node_engine = get_npm_package_node_engine(npm_bin, name, latest, env=npm_env) if active_node_ver else ""
                        if node_engine and not satisfies_node_engine(active_node_ver, node_engine):
                            status = "unchecked"
                            source = f"NPM Global (requires Node {node_engine}; installed {active_node_ver})"
                        else:
                            status = "outdated"
                        
                tools.append({
                    "name": name,
                    "installed": version,
                    "latest": latest,
                    "status": status,
                    "source": source,
                    "install_method": "NPM",
                    "homepage": f"https://www.npmjs.com/package/{name}",
                    "type": "cli"
                })
        except FileNotFoundError:
            pass
        except Exception as e:
            print(f"Warning: Failed checking NPM ({npm_bin}): {e}")
    return tools

def get_uv_tools():
    print("Checking Python (uv) tools...")
    tools = []
    uv_bin = os.path.expanduser("~/.local/bin/uv")
    if not os.path.exists(uv_bin):
        uv_bin = "uv"
    try:
        ls_res = subprocess.run([uv_bin, "tool", "list"], capture_output=True, text=True, timeout=15)
        if ls_res.returncode == 0:
            ctx = catalog_tls_context()
            for line in ls_res.stdout.splitlines():
                m = re.match(r'^([a-zA-Z0-9_\-\.]+)\s+v?([0-9][^\s]*)$', line.strip())
                if m:
                    name, installed_ver = m.groups()
                    latest_ver = installed_ver
                    status = "up_to_date"
                    try:
                        req = urllib.request.Request(f"https://pypi.org/pypi/{name}/json", headers={"User-Agent": "Mozilla/5.0"})
                        with urllib.request.urlopen(req, timeout=4, context=ctx) as response:
                            pypi_data = json.loads(response.read().decode('utf-8'))
                            latest_ver = pypi_data.get("info", {}).get("version", installed_ver)
                            if latest_ver != installed_ver:
                                status = "outdated"
                    except Exception:
                        pass
                    tools.append({
                        "name": name,
                        "installed": installed_ver,
                        "latest": latest_ver,
                        "status": status,
                        "source": "uv tool (PyPI)",
                        "install_method": "uv",
                        "homepage": f"https://pypi.org/project/{name}/",
                        "type": "cli"
                    })
    except FileNotFoundError:
        pass
    except Exception as e:
        print(f"Warning: Failed checking uv tools: {e}")
    return tools

def get_ai_cli_tools():
    print("Checking AI & Vibe-Coding CLI tools...")
    tools = []
    seen_bins = set()
    ctx = catalog_tls_context()
    local_bin = os.path.expanduser("~/.local/bin")

    def version_is_newer(inst_str, late_str):
        if not inst_str or not late_str or inst_str == late_str:
            return False
        p_inst, p_late = parse_version(inst_str), parse_version(late_str)
        if p_inst and p_late:
            max_len = max(len(p_inst), len(p_late))
            p_inst.extend([0] * (max_len - len(p_inst)))
            p_late.extend([0] * (max_len - len(p_late)))
            return p_late > p_inst
        return late_str != inst_str

    # 1. Grok Build / CLI (`grok`) — uses native `grok update --check --json`
    _, grok_bin = find_cli_bin("grok")
    if grok_bin:
        seen_bins.add("grok")
        try:
            res = subprocess.run([grok_bin, "update", "--check", "--json"], capture_output=True, text=True, timeout=8)
            if res.returncode == 0 and res.stdout.strip():
                gdata = json.loads(res.stdout.strip())
                inst_v = gdata.get("currentVersion", "Unknown")
                late_v = gdata.get("latestVersion", inst_v)
                status = "outdated" if gdata.get("updateAvailable") else "up_to_date"
                tools.append({
                    "name": "Grok Build / CLI (grok)",
                    "installed": inst_v,
                    "latest": late_v,
                    "status": status,
                    "source": "xAI CLI",
                    "install_method": "AI CLI",
                    "update_cmd": "grok update",
                    "homepage": "https://x.ai",
                    "type": "cli"
                })
        except Exception:
            pass

    # 2. Meta Muse (`muse`) — uses `.muse-version` and `api.meta.ai/muse-code/channels/muse-stable`
    _, muse_bin = find_cli_bin("muse")
    muse_ver_file = os.path.join(local_bin, ".muse-version")
    if muse_bin and os.path.exists(muse_ver_file):
        seen_bins.add("muse")
        try:
            with open(muse_ver_file, "r") as f:
                inst_v = f.read().strip()
            late_v = inst_v
            status = "up_to_date"
            try:
                req = urllib.request.Request("https://api.meta.ai/muse-code/channels/muse-stable", headers={"User-Agent": "muse-code/launcher-3"})
                with urllib.request.urlopen(req, timeout=5, context=ctx) as resp:
                    mdata = json.loads(resp.read().decode())
                    late_v = mdata.get("version", inst_v)
                    if late_v != inst_v:
                        status = "outdated"
            except Exception:
                pass
            tools.append({
                "name": "Meta Muse (muse)",
                "installed": inst_v,
                "latest": late_v,
                "status": status,
                "source": "Meta AI Channel",
                "install_method": "AI CLI",
                "update_cmd": "MUSE_SYNC_UPDATE=1 muse --version",
                "homepage": "https://meta.ai",
                "type": "cli"
            })
        except Exception:
            pass

    # 3. Herdr (`herdr`) — checks `https://herdr.dev/latest.json`
    _, herdr_bin = find_cli_bin("herdr")
    if herdr_bin:
        seen_bins.add("herdr")
        try:
            res = subprocess.run([herdr_bin, "--version"], capture_output=True, text=True, timeout=5)
            m = re.search(r'(\d+\.\d+\.\d+)', res.stdout)
            inst_v = m.group(1) if m else "Installed"
            late_v = inst_v
            status = "up_to_date"
            try:
                req = urllib.request.Request("https://herdr.dev/latest.json", headers={"User-Agent": "Mozilla/5.0"})
                with urllib.request.urlopen(req, timeout=5, context=ctx) as resp:
                    hdata = json.loads(resp.read().decode())
                    late_v = hdata.get("version", inst_v)
                    if version_is_newer(inst_v, late_v):
                        status = "outdated"
            except Exception:
                pass
            tools.append({
                "name": "Herdr Agent Workspace (herdr)",
                "installed": inst_v,
                "latest": late_v,
                "status": status,
                "source": "herdr.dev Manifest",
                "install_method": "AI CLI",
                "update_cmd": "herdr update",
                "homepage": "https://herdr.dev",
                "type": "cli"
            })
        except Exception:
            pass

    # 4. Hermes Agent (`hermes`) — checks `hermes --version` upstream git state
    _, hermes_bin = find_cli_bin("hermes")
    if hermes_bin:
        seen_bins.add("hermes")
        try:
            res = subprocess.run([hermes_bin, "--version"], capture_output=True, text=True, timeout=8)
            out = res.stdout.strip()
            m = re.search(r'v(\d+\.\d+\.\d+)', out)
            inst_v = m.group(1) if m else "Installed"
            if "Update available" in out:
                late_v = "Update Available"
                status = "outdated"
            else:
                late_v = inst_v
                status = "up_to_date"
            tools.append({
                "name": "Hermes Agent (hermes)",
                "installed": inst_v,
                "latest": late_v,
                "status": status,
                "source": "NousResearch Git",
                "install_method": "AI CLI",
                "update_cmd": "pgrep -x Hermes >/dev/null && { killall Hermes; hermes update --yes && open -a Hermes; } || hermes update --yes",
                "homepage": "https://github.com/NousResearch/hermes-agent",
                "type": "cli"
            })
        except Exception:
            pass

    # 5. OpenClaw (`openclaw` / `openclaw-safe-update`)
    openclaw_updater = os.path.join(local_bin, "openclaw-safe-update")
    openclaw_pkg_candidates = [
        "/opt/homebrew/lib/node_modules/openclaw/package.json",
        "/usr/local/lib/node_modules/openclaw/package.json",
    ]
    for pattern in [
        "/opt/homebrew/opt/node*/lib/node_modules/openclaw/package.json",
        "/usr/local/opt/node*/lib/node_modules/openclaw/package.json",
        os.path.expanduser("~/.nvm/versions/node/*/lib/node_modules/openclaw/package.json"),
    ]:
        openclaw_pkg_candidates.extend(sorted(_glob.glob(pattern), reverse=True))
    _, openclaw_bin = find_cli_bin("openclaw")
    if os.path.exists(openclaw_updater) or any(os.path.exists(p) for p in openclaw_pkg_candidates) or openclaw_bin:
        seen_bins.add("openclaw")
        try:
            inst_v = "Installed"
            # Pick the highest installed version across candidate package.json files (handles keg-only node@24 vs legacy /opt/homebrew)
            best_pkg_v = None
            for pkg_path in openclaw_pkg_candidates:
                if os.path.exists(pkg_path):
                    try:
                        with open(pkg_path, "r") as f:
                            cand_v = json.load(f).get("version")
                            if cand_v and (not best_pkg_v or version_is_newer(best_pkg_v, cand_v)):
                                best_pkg_v = cand_v
                    except Exception:
                        pass
            if best_pkg_v:
                inst_v = best_pkg_v
            elif openclaw_bin:
                res = subprocess.run([openclaw_bin, "--version"], capture_output=True, text=True, timeout=5)
                m = re.search(r'(\d+\.\d+\.\d+(?:\.\d+)?)', res.stdout)
                if m:
                    inst_v = m.group(1)
            late_v = inst_v
            status = "up_to_date"
            try:
                req = urllib.request.Request("https://registry.npmjs.org/openclaw/latest", headers={"User-Agent": "Mozilla/5.0"})
                with urllib.request.urlopen(req, timeout=5, context=ctx) as resp:
                    late_v = json.loads(resp.read().decode()).get("version", inst_v)
                    if inst_v != "Installed" and version_is_newer(inst_v, late_v):
                        status = "outdated"
            except Exception:
                pass
            tools.append({
                "name": "OpenClaw Gateway (openclaw)",
                "installed": inst_v,
                "latest": late_v,
                "status": status,
                "source": "OpenClaw NPM",
                "install_method": "AI CLI",
                "update_cmd": "openclaw-safe-update" if os.path.exists(openclaw_updater) else "npm install -g --force --allow-scripts=@google/genai,esbuild,koffi,protobufjs,openclaw openclaw@latest",
                "homepage": "https://www.npmjs.com/package/openclaw",
                "type": "cli"
            })
        except Exception:
            pass

    # 6. Antigravity CLI (`agy`)
    _, agy_bin = find_cli_bin("agy")
    if agy_bin:
        seen_bins.add("agy")
        try:
            res = subprocess.run([agy_bin, "--version"], capture_output=True, text=True, timeout=5)
            inst_v = res.stdout.strip().splitlines()[0] if res.stdout.strip() else "Installed"
            tools.append({
                "name": "Antigravity CLI (agy)",
                "installed": inst_v,
                "latest": inst_v,
                "status": "up_to_date",
                "source": "Antigravity Bundle",
                "install_method": "AI CLI",
                "update_cmd": "open -a Antigravity",
                "homepage": "https://idx.dev",
                "type": "cli"
            })
        except Exception:
            pass

    # 7. Comprehensive Registry Catalog of Major AI & Vibe-Coding CLIs
    # (Aligned with the Herdr Agent-Detection Catalog + NPM/PyPI/GitHub Releases)
    CATALOG = [
        {
            "bins": ["claude"],
            "display": "Claude Code (claude)",
            "kind": "npm",
            "target": "@anthropic-ai/claude-code",
            "source": "Anthropic CLI",
            "update_cmd": "claude update",
            "homepage": "https://docs.anthropic.com/en/docs/claude-code"
        },
        {
            "bins": ["codex"],
            "display": "OpenAI Codex (codex)",
            "kind": "npm",
            "target": "@openai/codex",
            "source": "OpenAI CLI",
            "update_cmd": "codex update",
            "homepage": "https://github.com/openai/codex"
        },
        {
            "bins": ["gemini"],
            "display": "Google Gemini CLI (gemini)",
            "kind": "npm",
            "target": "@google/gemini-cli",
            "source": "Google Gemini NPM",
            "update_cmd": "npm install -g --force @google/gemini-cli@latest",
            "homepage": "https://github.com/google-gemini/gemini-cli"
        },
        {
            "bins": ["kimi"],
            "display": "Moonshot Kimi Code (kimi)",
            "kind": "pypi",
            "target": "kimi-cli",
            "source": "Moonshot PyPI",
            "update_cmd": "uv tool upgrade kimi-cli",
            "homepage": "https://pypi.org/project/kimi-cli/"
        },
        {
            "bins": ["vibe"],
            "display": "Mistral Vibe (vibe)",
            "kind": "pypi",
            "target": "mistral-vibe",
            "source": "Mistral AI PyPI",
            "update_cmd": "uv tool upgrade mistral-vibe",
            "homepage": "https://pypi.org/project/mistral-vibe/"
        },
        {
            "bins": ["amp"],
            "display": "Sourcegraph Amp (amp)",
            "kind": "npm",
            "target": "@sourcegraph/amp",
            "source": "Sourcegraph NPM",
            "update_cmd": "amp update",
            "homepage": "https://ampcode.com"
        },
        {
            "bins": ["opencode"],
            "display": "OpenCode AI (opencode)",
            "kind": "npm",
            "target": "@opencode/cli",
            "source": "OpenCode NPM",
            "update_cmd": "opencode upgrade",
            "homepage": "https://opencode.ai"
        },
        {
            "bins": ["qwen"],
            "display": "Alibaba Qwen Code (qwen)",
            "kind": "npm",
            "target": "@qwen-code/qwen-code",
            "source": "Qwen Code NPM",
            "update_cmd": "npm install -g --force @qwen-code/qwen-code@latest",
            "homepage": "https://github.com/QwenLM/qwen-code"
        },
        {
            "bins": ["cline"],
            "display": "Cline CLI (cline)",
            "kind": "npm",
            "target": "cline",
            "source": "Cline NPM",
            "update_cmd": "npm install -g --force cline@latest",
            "homepage": "https://cline.bot"
        },
        {
            "bins": ["kilo", "kilocode"],
            "display": "Kilo Code CLI (kilo)",
            "kind": "npm",
            "target": "@kilocode/cli",
            "source": "Kilo Code NPM",
            "update_cmd": "npm install -g --force @kilocode/cli@latest",
            "homepage": "https://kilocode.ai"
        },
        {
            "bins": ["pi"],
            "display": "Pi Coding Agent (pi)",
            "kind": "npm",
            "target": "@mariozechner/pi-coding-agent",
            "source": "Pi Agent NPM",
            "update_cmd": "npm install -g --force @mariozechner/pi-coding-agent@latest",
            "homepage": "https://www.npmjs.com/package/@mariozechner/pi-coding-agent"
        },
        {
            "bins": ["copilot", "github-copilot"],
            "display": "GitHub Copilot CLI (copilot)",
            "kind": "npm",
            "target": "@github/copilot",
            "source": "GitHub NPM",
            "update_cmd": "npm install -g --force @github/copilot@latest",
            "homepage": "https://github.com/features/copilot/cli"
        },
        {
            "bins": ["aider"],
            "display": "Aider AI Pair Programmer (aider)",
            "kind": "pypi",
            "target": "aider-chat",
            "source": "Aider PyPI",
            "update_cmd": "aider --upgrade",
            "homepage": "https://aider.chat"
        },
        {
            "bins": ["letta"],
            "display": "Letta Code (letta)",
            "kind": "pypi",
            "target": "letta",
            "source": "Letta PyPI",
            "update_cmd": "uv tool upgrade letta",
            "homepage": "https://www.letta.com"
        },
        {
            "bins": ["openhands"],
            "display": "OpenHands AI Agent (openhands)",
            "kind": "pypi",
            "target": "openhands-ai",
            "source": "OpenHands PyPI",
            "update_cmd": "uv tool upgrade openhands-ai",
            "homepage": "https://all-hands.dev"
        },
        {
            "bins": ["goose"],
            "display": "Block Goose Agent (goose)",
            "kind": "github",
            "target": "block/goose",
            "source": "GitHub Releases",
            "update_cmd": "goose update",
            "homepage": "https://block.github.io/goose/"
        },
        {
            "bins": ["mercury"],
            "display": "Mercury CLI (mercury)",
            "kind": "github",
            "target": "MercuryTechnologies/mercury-cli",
            "source": "GitHub Releases",
            "update_cmd": "mercury upgrade",
            "homepage": "https://mercury.com"
        },
        {
            "bins": ["basecamp"],
            "display": "Basecamp CLI (basecamp)",
            "kind": "github",
            "target": "basecamp/basecamp-cli",
            "source": "GitHub Releases",
            "update_cmd": "basecamp upgrade",
            "homepage": "https://github.com/basecamp/basecamp-cli"
        },
        {
            "bins": ["cursor-agent"],
            "display": "Cursor Agent CLI (cursor-agent)",
            "kind": "self",
            "target": "",
            "source": "Cursor CLI",
            "update_cmd": "cursor-agent update",
            "homepage": "https://cursor.com"
        },
        {
            "bins": ["droid"],
            "display": "Factory Droid CLI (droid)",
            "kind": "self",
            "target": "",
            "source": "Factory AI CLI",
            "update_cmd": "droid update",
            "homepage": "https://factory.ai"
        },
        {
            "bins": ["devin"],
            "display": "Cognition Devin CLI (devin)",
            "kind": "self",
            "target": "",
            "source": "Cognition CLI",
            "update_cmd": "devin update",
            "homepage": "https://devin.ai"
        },
        {
            "bins": ["kiro", "kiro-cli"],
            "display": "AWS Kiro CLI (kiro)",
            "kind": "self",
            "target": "",
            "source": "Kiro CLI",
            "update_cmd": "kiro update",
            "homepage": "https://kiro.dev"
        },
        {
            "bins": ["qoder", "qodercli"],
            "display": "Qoder CLI (qodercli)",
            "kind": "self",
            "target": "",
            "source": "Qoder CLI",
            "update_cmd": "qodercli update",
            "homepage": "https://qoder.com"
        }
    ]

    for entry in CATALOG:
        matched_name, bin_path = find_cli_bin(entry["bins"])
        if not bin_path or matched_name in seen_bins:
            continue
        seen_bins.add(matched_name)
        try:
            res = subprocess.run([bin_path, "--version"], capture_output=True, text=True, timeout=5)
            out = (res.stdout + " " + res.stderr).strip()
            m = re.search(r'(\d+\.\d+\.\d+(?:-[A-Za-z0-9\._]+)?)', out)
            inst_v = m.group(1) if m else None
            # For npm-managed CLIs, also check installed package.json across Node prefixes
            # in case a newer global install lives under keg-only node@XX while an older binary is in /opt/homebrew/bin
            if entry["kind"] == "npm":
                pkg_v = find_npm_pkg_version(entry["target"])
                if pkg_v and (not inst_v or version_is_newer(inst_v, pkg_v)):
                    inst_v = pkg_v
            if not inst_v:
                continue
            late_v = inst_v
            status = "up_to_date"

            if entry["kind"] == "npm":
                try:
                    req = urllib.request.Request(f"https://registry.npmjs.org/{entry['target']}/latest", headers={"User-Agent": "Mozilla/5.0"})
                    with urllib.request.urlopen(req, timeout=5, context=ctx) as resp:
                        late_v = json.loads(resp.read().decode()).get("version", inst_v)
                        if version_is_newer(inst_v, late_v):
                            status = "outdated"
                except Exception:
                    pass
            elif entry["kind"] == "pypi":
                try:
                    req = urllib.request.Request(f"https://pypi.org/pypi/{entry['target']}/json", headers={"User-Agent": "Mozilla/5.0"})
                    with urllib.request.urlopen(req, timeout=5, context=ctx) as resp:
                        late_v = json.loads(resp.read().decode()).get("info", {}).get("version", inst_v)
                        if version_is_newer(inst_v, late_v):
                            status = "outdated"
                except Exception:
                    pass
            elif entry["kind"] == "github":
                try:
                    req = urllib.request.Request(f"https://api.github.com/repos/{entry['target']}/releases/latest", headers={"User-Agent": "Mozilla/5.0"})
                    with urllib.request.urlopen(req, timeout=5, context=ctx) as resp:
                        tag = json.loads(resp.read().decode()).get("tag_name", "")
                        if tag:
                            late_v = tag.lstrip("v")
                            if version_is_newer(inst_v, late_v):
                                status = "outdated"
                except Exception:
                    pass

            tools.append({
                "name": entry["display"],
                "installed": inst_v,
                "latest": late_v,
                "status": status,
                "source": entry["source"],
                "install_method": "AI CLI",
                "update_cmd": entry["update_cmd"],
                "homepage": entry["homepage"],
                "type": "cli"
            })
        except Exception:
            pass

    return tools

def get_pipx_tools():
    print("Checking Python (pipx) tools...")
    tools = []
    try:
        ls_res = subprocess.run(["pipx", "list", "--json"], capture_output=True, text=True, timeout=15)
        if ls_res.returncode == 0:
            ls_data = json.loads(ls_res.stdout)
            venvs = ls_data.get("venvs", {})
            for name, info in venvs.items():
                version = info.get("metadata", {}).get("main_package", {}).get("package_version", "Unknown")
                tools.append({
                    "name": name,
                    "installed": version,
                    "latest": version,
                    "status": "up_to_date",
                    "source": "Pipx",
                    "install_method": "Pipx",
                    "homepage": f"https://pypi.org/project/{name}/",
                    "type": "cli"
                })
            
            import urllib.request
            for tool in tools:
                try:
                    req = urllib.request.Request(f"https://pypi.org/pypi/{tool['name']}/json")
                    with urllib.request.urlopen(req, timeout=3) as response:
                        pypi_data = json.loads(response.read().decode('utf-8'))
                        latest = pypi_data.get("info", {}).get("version", tool['installed'])
                        tool['latest'] = latest
                        if latest != tool['installed']:
                            tool['status'] = "outdated"
                except:
                    pass
    except FileNotFoundError:
        print("pipx not found, skipping...")
    except Exception as e:
        print(f"Warning: Failed checking pipx: {e}")
    return tools

def get_brew_formulae():
    print("Checking Homebrew Formulae (CLI)...")
    tools = []
    try:
        leaves_res = subprocess.run(["brew", "leaves"], capture_output=True, text=True, timeout=15)
        if leaves_res.returncode != 0:
            return tools
        leaves = set(leaves_res.stdout.strip().split('\n'))
        
        info_res = subprocess.run(["brew", "info", "--json=v2", "--installed"], capture_output=True, text=True, timeout=30)
        outdated_res = subprocess.run(["brew", "outdated", "--formula", "--json"], capture_output=True, text=True, timeout=30)
        
        installed_info = {}
        if info_res.returncode == 0:
            info_data = json.loads(info_res.stdout)
            for f in info_data.get("formulae", []):
                installed_info[f["name"]] = f
                
        # Always surface Homebrew `bash` if installed (even if installed as a dependency rather than a top-level leaf)
        if "bash" in installed_info:
            leaves.add("bash")
                
        outdated_info = {}
        if outdated_res.returncode == 0:
            outdated_data = json.loads(outdated_res.stdout)
            for f in outdated_data.get("formulae", []):
                outdated_info[f["name"]] = f
                
        for name in leaves:
            if not name: continue
            info = installed_info.get(name, {})
            installed_ver = info.get("installed", [{}])[0].get("version", "Unknown") if info.get("installed") else "Unknown"
            
            latest_ver = installed_ver
            status = "up_to_date"
            
            if name in outdated_info:
                latest_ver = outdated_info[name].get("current_version", installed_ver)
                status = "outdated"
                
            tools.append({
                "name": name,
                "installed": installed_ver,
                "latest": latest_ver,
                "status": status,
                "source": "Homebrew Formula",
                "install_method": "Homebrew CLI",
                "homepage": info.get("homepage", ""),
                "type": "cli"
            })
    except FileNotFoundError:
        print("brew not found, skipping...")
    except Exception as e:
        print(f"Warning: Failed checking Homebrew Formulae: {e}")
    return tools

def fetch_brew_formula_latest(formula_name):
    """Fetch the latest stable version of a Homebrew formula from formulae.brew.sh."""
    url = f"https://formulae.brew.sh/api/formula/{formula_name}.json"
    req = urllib.request.Request(url, headers={"User-Agent": "AppMechanic-macOS"})
    ctx = catalog_tls_context()
    try:
        with urllib.request.urlopen(req, timeout=5, context=ctx) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            return data.get("versions", {}).get("stable")
    except Exception:
        return None

def check_macos_bash(existing_cli_names):
    """Detect if the Mac only has Apple's legacy /bin/bash (3.2.x from 2007) without Homebrew bash installed."""
    if "bash" in existing_cli_names:
        return []
    print("Checking macOS Bash version...")
    try:
        # Check if a modern Homebrew bash binary already exists on disk even if `brew leaves` didn't return it
        for brew_bash in ("/opt/homebrew/bin/bash", "/usr/local/bin/bash"):
            if os.path.exists(brew_bash) and os.access(brew_bash, os.X_OK):
                res = subprocess.run([brew_bash, "--version"], capture_output=True, text=True, timeout=5)
                m = re.search(r"version\s+(\d+\.\d+(?:\.\d+)?)", res.stdout)
                if m:
                    inst_ver = m.group(1)
                    latest_ver = fetch_brew_formula_latest("bash") or inst_ver
                    status = "outdated" if parse_version(latest_ver) > parse_version(inst_ver) else "up_to_date"
                    return [{
                        "name": "bash",
                        "installed": inst_ver,
                        "latest": latest_ver,
                        "status": status,
                        "source": "Homebrew Formula",
                        "install_method": "Homebrew CLI",
                        "homepage": "https://www.gnu.org/software/bash/",
                        "type": "cli"
                    }]

        # Otherwise inspect Apple's system /bin/bash (typically 3.2.57 from 2007 due to GPLv3 freeze)
        if os.path.exists("/bin/bash"):
            res = subprocess.run(["/bin/bash", "--version"], capture_output=True, text=True, timeout=5)
            m = re.search(r"version\s+(\d+\.\d+(?:\.\d+)?)", res.stdout)
            installed_ver = m.group(1) if m else "3.2.57"
            major_ver = int(installed_ver.split(".")[0]) if installed_ver and installed_ver[0].isdigit() else 3
            if major_ver < 4:
                latest_ver = fetch_brew_formula_latest("bash") or "5.3"
                return [{
                    "name": "bash",
                    "installed": f"{installed_ver} (macOS)",
                    "latest": latest_ver,
                    "status": "outdated",
                    "source": "macOS Legacy /bin/bash → Homebrew Formula",
                    "install_method": "Homebrew CLI",
                    "update_cmd": "brew install bash",
                    "homepage": "https://www.gnu.org/software/bash/",
                    "type": "cli"
                }]
    except Exception as e:
        print(f"Warning: Failed checking macOS bash: {e}")
    return []

def check_app_mechanic_github_update(installed_ver):
    """Fetch the latest App Mechanic release version from GitHub Releases."""
    url = "https://api.github.com/repos/liederdigital/app-mechanic/releases/latest"
    req = urllib.request.Request(url, headers={"User-Agent": "AppMechanic-macOS"})
    ctx = catalog_tls_context()
    try:
        with urllib.request.urlopen(req, timeout=5, context=ctx) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="ignore"))
        tag = str(data.get("tag_name", "")).strip().lstrip("vV")
        if tag and parse_version(tag):
            return tag
    except Exception:
        pass
    return installed_ver

def check_mothsoftware_kaju_update(installed_ver):
    """Fetch Moth Software's signed Kaju feed (UpdateInformation.json) for Mail Archiver X."""
    url = "https://www.mothsoftware.com/UpdateInformation.json"
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    ctx = catalog_tls_context()
    try:
        with urllib.request.urlopen(req, timeout=6, context=ctx) as resp:
            raw = resp.read().decode("utf-8", errors="ignore")
        idx = raw.find("[")
        if idx != -1:
            entries = json.loads(raw[idx:])
            best_ver = installed_ver
            best_tuple = parse_version(installed_ver)
            for entry in entries:
                if isinstance(entry, dict):
                    v = str(entry.get("Version", "")).strip()
                    # Skip beta/alpha/dev entries (e.g. 8.3b1)
                    if re.search(r'[dab]\d+', v, re.IGNORECASE):
                        continue
                    vt = parse_version(v)
                    if vt and (not best_tuple or vt > best_tuple):
                        best_tuple = vt
                        best_ver = v
            return best_ver
    except Exception:
        pass
    return installed_ver

def check_sparkle_appcast_update(feed_url, installed_ver):
    """Check a Sparkle Appcast XML feed (SUFeedURL) and return the highest stable version string."""
    if not feed_url or not feed_url.startswith("http"):
        return installed_ver
    req = urllib.request.Request(feed_url, headers={"User-Agent": "AppMechanic-macOS/1.0"})
    ctx = catalog_tls_context()
    try:
        with urllib.request.urlopen(req, timeout=5, context=ctx) as resp:
            xml = resp.read().decode("utf-8", "ignore")
        shorts = re.findall(r'sparkle:shortVersionString[=>"\s]+([0-9]+\.[0-9]+(?:\.[0-9]+)*)', xml)
        candidates = [s for s in shorts if parse_version(s)]
        if not candidates:
            vers = re.findall(r'sparkle:version[=>"\s]+([0-9]+\.[0-9]+(?:\.[0-9]+)*)', xml)
            candidates = [v for v in vers if parse_version(v)]
        if candidates:
            best = max(candidates, key=parse_version)
            if parse_version(best) >= parse_version(installed_ver):
                return best
    except Exception:
        pass
    return installed_ver

def check_4kdownload_appcast_update(feed_url):
    """Return the latest macOS version from a 4K Download multi-OS appcast XML feed, or None on failure."""
    if not feed_url or not feed_url.startswith("http"):
        return None
    req = urllib.request.Request(feed_url, headers={"User-Agent": "AppMechanic-macOS/1.0"})
    ctx = catalog_tls_context()
    try:
        with urllib.request.urlopen(req, timeout=5, context=ctx) as resp:
            xml = resp.read().decode("utf-8", "ignore")
        candidates = []
        for item in re.findall(r'<item>(.*?)</item>', xml, re.DOTALL):
            if "mac-armv8" not in item and "mac-64" not in item:
                continue
            title_m = re.search(r'<title>\s*Version\s+([0-9]+\.[0-9]+(?:\.[0-9]+)*)\s*</title>', item, re.IGNORECASE)
            if title_m and parse_version(title_m.group(1)):
                candidates.append(title_m.group(1))
                continue
            ver_m = re.search(r'<sparkle:version>\s*([0-9]+\.[0-9]+\.[0-9]+)(?:\.[0-9]+)?\s*</sparkle:version>', item)
            if ver_m and parse_version(ver_m.group(1)):
                candidates.append(ver_m.group(1))
        if candidates:
            return max(candidates, key=parse_version)
    except Exception:
        pass
    return None

def check_electron_updater_feed(bundle_path, installed_ver):
    """Check Contents/Resources/app-update.yml (electron-updater generic/github feeds) when present."""
    yml_path = os.path.join(bundle_path, "Contents", "Resources", "app-update.yml")
    if not os.path.exists(yml_path):
        return None
    try:
        with open(yml_path, "r", encoding="utf-8", errors="ignore") as f:
            yml_text = f.read()
        provider_m = re.search(r'^\s*provider:\s*([^\s#]+)', yml_text, re.M)
        provider = provider_m.group(1).strip(" '\"") if provider_m else ""
        ctx = catalog_tls_context()
        if provider == "generic":
            url_m = re.search(r'^\s*url:\s*([^\s#]+)', yml_text, re.M)
            base_url = url_m.group(1).strip(" '\"") if url_m else ""
            if base_url.startswith("http"):
                manifest_url = base_url.rstrip("/") + "/latest-mac.yml"
                req = urllib.request.Request(manifest_url, headers={"User-Agent": "AppMechanic-macOS/1.0"})
                with urllib.request.urlopen(req, timeout=5, context=ctx) as resp:
                    manifest = resp.read().decode("utf-8", "ignore")
                ver_m = re.search(r'^version:\s*([^\s#]+)', manifest, re.M)
                if ver_m:
                    late_v = ver_m.group(1).strip(" '\"")
                    return (late_v, "electron-updater Feed", base_url)
        elif provider == "github":
            owner_m = re.search(r'^\s*owner:\s*([^\s#]+)', yml_text, re.M)
            repo_m = re.search(r'^\s*repo:\s*([^\s#]+)', yml_text, re.M)
            owner = owner_m.group(1).strip(" '\"") if owner_m else ""
            repo = repo_m.group(1).strip(" '\"") if repo_m else ""
            if owner and repo:
                gh_url = f"https://api.github.com/repos/{owner}/{repo}/releases/latest"
                req = urllib.request.Request(gh_url, headers={"User-Agent": "AppMechanic-macOS/1.0"})
                with urllib.request.urlopen(req, timeout=5, context=ctx) as resp:
                    data = json.loads(resp.read().decode("utf-8", "ignore"))
                tag = str(data.get("tag_name") or "").lstrip("v")
                if tag and parse_version(tag):
                    return (tag, f"GitHub Releases ({owner}/{repo})", f"https://github.com/{owner}/{repo}")
                return (installed_ver, f"GitHub Releases ({owner}/{repo})", f"https://github.com/{owner}/{repo}")
    except Exception:
        pass
    return None

# Registry of rebranded macOS applications so legacy and renamed `.app` bundles cross-match casks
# and display the rebrand clearly in the dashboard.
APP_REBRAND_MAP = {
    "superset.app": {
        "aliases": ["paradev.app", "superset.app"],
        "tokens": ["paradev", "superset"],
        "display_name": "Superset (now Paradev)",
        "rebrand_url": "https://paradev.com"
    },
    "paradev.app": {
        "aliases": ["paradev.app", "superset.app"],
        "tokens": ["paradev", "superset"],
        "display_name": "Paradev (formerly Superset)",
        "rebrand_url": "https://paradev.com"
    }
}

BUNDLE_ID_REBRAND_MAP = {
    "com.superset.desktop": "superset.app",
    "com.paradev.desktop": "paradev.app",
}

def resolve_jetbrains_product_version(bundle_path, short_ver):
    """Extract the full X.Y.Z release version from JetBrains / Android Studio product-info.json when Info.plist only has X.Y."""
    prod_info_path = os.path.join(bundle_path, "Contents", "Resources", "product-info.json")
    if not os.path.exists(prod_info_path):
        return short_ver
    try:
        with open(prod_info_path, "r", encoding="utf-8") as f:
            pdata = json.load(f)
        # dataDirectoryName is e.g. "AndroidStudio2026.2.2" -> "2026.2.2"
        data_dir = str(pdata.get("dataDirectoryName") or "")
        m = re.search(r'(\d{4}\.\d+(?:\.\d+)+)', data_dir)
        if m:
            ver_from_dir = m.group(1)
            if len(parse_version(ver_from_dir)) > len(parse_version(short_ver)):
                return ver_from_dir
    except Exception:
        pass
    return short_ver

def resolve_obsidian_asar_version(short_ver):
    """Resolve the active self-updated obsidian-*.asar version when Obsidian's outer Electron Info.plist lags behind."""
    obs_dir = os.path.expanduser("~/Library/Application Support/obsidian")
    if not os.path.isdir(obs_dir):
        return short_ver
    best_ver = short_ver
    best_tuple = parse_version(short_ver)
    try:
        for asar_path in _glob.glob(os.path.join(obs_dir, "obsidian-*.asar")):
            m = re.match(r'^obsidian-(\d+\.\d+(?:\.\d+)*)\.asar$', os.path.basename(asar_path))
            if m:
                cand = m.group(1)
                cand_tuple = parse_version(cand)
                if cand_tuple and (not best_tuple or cand_tuple > best_tuple):
                    best_tuple = cand_tuple
                    best_ver = cand
    except Exception:
        pass
    return best_ver

def run_scan():
    global cached_scan_data, last_scan_time, is_scanning
    with scan_lock:
        is_scanning = True
        try:
            return _run_scan_impl()
        finally:
            is_scanning = False

def _run_scan_impl():
    global cached_scan_data, last_scan_time
    print("Scanning installed applications...")
    apps_dir = "/Applications"
    casks = fetch_brew_casks()
    mas_outdated = get_mas_outdated()
    mas_installed = get_mas_installed()
    installed_casks = get_installed_casks()
    
    ignored_file = os.path.join(HISTORY_DIR, "ignored_releases.json")
    ignored_releases = {}
    if os.path.exists(ignored_file):
        try:
            with open(ignored_file, 'r') as f:
                ignored_releases = json.load(f)
        except Exception:
            pass

    false_alarms_file = os.path.join(HISTORY_DIR, "false_alarms.json")
    false_alarms = {}
    if os.path.exists(false_alarms_file):
        try:
            with open(false_alarms_file, 'r') as f:
                false_alarms = json.load(f)
        except Exception:
            pass

    def is_marked_false_alarm(app_name, installed_v):
        entry = false_alarms.get(app_name)
        if not entry:
            return False
        if isinstance(entry, dict):
            return entry.get("installed") == installed_v or not entry.get("installed")
        return True
            
    app_to_latest = {}
    cask_by_token = {}
    bundle_id_to_cask = {}
    name_to_cask = {}
    
    def is_unstable_cask(t):
        unstable_keywords = ['beta', 'nightly', 'dev', 'alpha', 'pre', 'rc', 'edge', 'insiders', 'canary', 'ptb']
        return any(kw in t.lower() for kw in unstable_keywords)

    def _register_app_key(app_key, token, version, homepage, overwrite_exact=True):
        app_key = app_key.lower()
        name_without_app = app_key.replace('.app', '')
        slug_name = name_without_app.replace(' ', '-')
        is_exact = token.lower() in (name_without_app, slug_name)
        if app_key in app_to_latest:
            existing_token, _, _ = app_to_latest[app_key]
            if overwrite_exact and is_exact:
                app_to_latest[app_key] = (token, version, homepage)
            elif is_unstable_cask(existing_token) and not is_unstable_cask(token):
                app_to_latest[app_key] = (token, version, homepage)
        else:
            app_to_latest[app_key] = (token, version, homepage)

    for cask in casks:
        token = cask.get("token", "")
        version = cask.get("version", "")
        homepage = cask.get("homepage", "")
        if token:
            cask_by_token[token.lower()] = (token, version, homepage)
        artifacts = cask.get("artifacts", [])
        has_app_artifact = False
        for art in artifacts:
            if not isinstance(art, dict):
                continue
            if "app" in art:
                has_app_artifact = True
                app_list = art["app"]
                if isinstance(app_list, str):
                    app_list = [app_list]
                if isinstance(app_list, list):
                    for a in app_list:
                        if isinstance(a, str):
                            _register_app_key(os.path.basename(a), token, version, homepage, overwrite_exact=True)
                        elif isinstance(a, dict) and isinstance(a.get("target"), str):
                            # e.g. grammarly-desktop: ["Grammarly Installer.app", {"target": "Grammarly Desktop.app"}]
                            _register_app_key(os.path.basename(a["target"]), token, version, homepage, overwrite_exact=True)
        # For .pkg and installer casks that do not declare an `app` artifact, index their display names,
        # `/Applications/*.app` uninstall delete paths, and quit/signal CFBundleIdentifiers.
        if not has_app_artifact:
            for cname in cask.get("name", []) or []:
                if isinstance(cname, str) and cname.strip():
                    ckey = cname.strip().lower()
                    if ckey not in name_to_cask or (is_unstable_cask(name_to_cask[ckey][0]) and not is_unstable_cask(token)):
                        name_to_cask[ckey] = (token, version, homepage)
            for art in artifacts:
                if not isinstance(art, dict):
                    continue
                if "uninstall" in art and isinstance(art["uninstall"], list):
                    for uitem in art["uninstall"]:
                        if not isinstance(uitem, dict):
                            continue
                        # Extract /Applications/*.app paths from pkg/installer uninstall delete rules (e.g. zoom.us.app, lghub.app, logioptionsplus.app)
                        del_paths = uitem.get("delete", [])
                        if isinstance(del_paths, str):
                            del_paths = [del_paths]
                        if isinstance(del_paths, list):
                            for dp in del_paths:
                                if isinstance(dp, str) and dp.startswith("/Applications/") and dp.lower().endswith(".app"):
                                    _register_app_key(os.path.basename(dp), token, version, homepage, overwrite_exact=True)
                        # Extract CFBundleIdentifiers from quit / signal rules (e.g. cloudflare-warp, tailscale-app, adobe-acrobat-pro, google-drive)
                        quit_ids = uitem.get("quit", [])
                        if isinstance(quit_ids, str):
                            quit_ids = [quit_ids]
                        if isinstance(quit_ids, list):
                            for qid in quit_ids:
                                if isinstance(qid, str) and "." in qid:
                                    qkey = qid.lower()
                                    if qkey not in bundle_id_to_cask or (is_unstable_cask(bundle_id_to_cask[qkey][0]) and not is_unstable_cask(token)):
                                        bundle_id_to_cask[qkey] = (token, version, homepage)
                        sig_spec = uitem.get("signal", [])
                        if isinstance(sig_spec, list):
                            for s_entry in sig_spec:
                                if isinstance(s_entry, str) and "." in s_entry:
                                    skey = s_entry.lower()
                                    if skey not in bundle_id_to_cask or (is_unstable_cask(bundle_id_to_cask[skey][0]) and not is_unstable_cask(token)):
                                        bundle_id_to_cask[skey] = (token, version, homepage)
                                elif isinstance(s_entry, list) and len(s_entry) >= 2 and isinstance(s_entry[1], str) and "." in s_entry[1]:
                                    skey = s_entry[1].lower()
                                    if skey not in bundle_id_to_cask or (is_unstable_cask(bundle_id_to_cask[skey][0]) and not is_unstable_cask(token)):
                                        bundle_id_to_cask[skey] = (token, version, homepage)

    # Explicit bundle-ID mappings for pkg-installed apps where another cask's uninstall stanza quits their helper
    # or where the bundle name uses different spacing than the cask
    for explicit_bid, explicit_tok in (
        ("com.displaylink.displaylinkuseragent", "displaylink"),
        ("com.logitech.logitune", "logitune"),
        ("de.appsolute.mamp", "mamp"),
        ("de.appsolute.mamppro", "mamp"),
        ("com.google.googleearthpro", "google-earth-pro"),
        ("org.pqrs.karabiner-elements.settings", "karabiner-elements"),
    ):
        if explicit_tok in cask_by_token:
            bundle_id_to_cask[explicit_bid] = cask_by_token[explicit_tok]

    def resolve_cask_info(app_filename, b_id=""):
        key = app_filename.lower()
        rebrand_key = key if key in APP_REBRAND_MAP else BUNDLE_ID_REBRAND_MAP.get(b_id, "")
        if rebrand_key and rebrand_key in APP_REBRAND_MAP:
            rmeta = APP_REBRAND_MAP[rebrand_key]
            for alias_app in rmeta.get("aliases", []):
                if alias_app in app_to_latest:
                    tok, ver, hp = app_to_latest[alias_app]
                    return (tok, ver, rmeta.get("rebrand_url") or hp)
            for tok_name in rmeta.get("tokens", []):
                if tok_name in cask_by_token:
                    tok, ver, hp = cask_by_token[tok_name]
                    return (tok, ver, rmeta.get("rebrand_url") or hp)
        clean_name = key[:-4] if key.endswith(".app") else key
        slug_name = clean_name.replace(" ", "-")
        if key in app_to_latest:
            matched = app_to_latest[key]
            # If app_to_latest matched a multi-app suite cask (e.g. microsoft-office) via uninstall delete paths,
            # prefer the dedicated individual cask when one exists (e.g. microsoft-word, microsoft-excel, onedrive).
            if matched[0].lower() not in (clean_name, slug_name) and clean_name in name_to_cask:
                cand = name_to_cask[clean_name]
                if cand[0].lower() in (clean_name, slug_name):
                    return cand
            return matched
        if b_id and b_id.lower() in bundle_id_to_cask:
            return bundle_id_to_cask[b_id.lower()]
        if clean_name in name_to_cask:
            return name_to_cask[clean_name]
        if clean_name.replace("-", " ") in name_to_cask:
            return name_to_cask[clean_name.replace("-", " ")]
        return None

    report_data = []
    
    if not os.path.exists(apps_dir):
        print(f"Error: {apps_dir} directory not found.")
        return []

    top_entries = sorted(os.listdir(apps_dir))
    top_app_names = {f.lower() for f in top_entries if f.endswith(".app") and not f.startswith(".")}
    app_bundles = []
    for entry in top_entries:
        if entry.startswith("."):
            continue
        full_entry = os.path.join(apps_dir, entry)
        if entry.endswith(".app"):
            app_bundles.append((entry, full_entry))
        elif os.path.isdir(full_entry) and entry.lower() != "utilities":
            try:
                for sub in sorted(os.listdir(full_entry)):
                    if sub.endswith(".app") and not sub.startswith(".") and sub.lower() not in top_app_names:
                        if any(skip in sub.lower() for skip in ("uninstaller", "distiller", "launcher")):
                            continue
                        app_bundles.append((sub, os.path.join(full_entry, sub)))
            except Exception:
                pass

    app_bundles.sort(key=lambda x: x[0].lower())

    for item, bundle_path in app_bundles:
        name_clean = item[:-4]
        plist_path = os.path.join(bundle_path, "Contents", "Info.plist")
        wrapper_plist_path = os.path.join(bundle_path, "WrappedBundle", "Info.plist")
        wrapper_itunes_path = os.path.join(bundle_path, "Wrapper", "iTunesMetadata.plist")
        installed_ver = "Unknown"
        short_ver = ""
        bundle_ver = ""
        bundle_id = ""
        sparkle_feed_url = ""
        wrapper_mas_id = None
        
        target_plist_path = plist_path if os.path.exists(plist_path) else (wrapper_plist_path if os.path.exists(wrapper_plist_path) else "")
        if target_plist_path:
            try:
                with open(target_plist_path, 'rb') as f:
                    plist = plistlib.load(f)
                    bundle_id = str(plist.get("CFBundleIdentifier") or "")
                    short_ver = str(plist.get("CFBundleShortVersionString") or "")
                    bundle_ver = str(plist.get("CFBundleVersion") or "")
                    sparkle_feed_url = str(plist.get("SUFeedURL") or "")
                    installed_ver = short_ver or bundle_ver or "Unknown"
                    if not parse_version(installed_ver) and parse_version(bundle_ver):
                        installed_ver = bundle_ver
                    installed_ver = resolve_jetbrains_product_version(bundle_path, installed_ver)
                    if bundle_id == "md.obsidian":
                        installed_ver = resolve_obsidian_asar_version(installed_ver)
                    if installed_ver in ("0.0.0", "0.0.1", "Unknown") and bundle_id == "com.nousresearch.hermes":
                        _, hermes_bin = find_cli_bin("hermes")
                        if hermes_bin:
                            h_res = subprocess.run([hermes_bin, "--version"], capture_output=True, text=True, timeout=5)
                            h_match = re.search(r'v(\d+\.\d+\.\d+)', h_res.stdout)
                            if h_match:
                                installed_ver = h_match.group(1)
            except Exception:
                pass

        if os.path.exists(wrapper_itunes_path):
            try:
                with open(wrapper_itunes_path, 'rb') as f:
                    itunes_pl = plistlib.load(f)
                    if itunes_pl.get("itemId"):
                        wrapper_mas_id = str(itunes_pl.get("itemId"))
                    if installed_ver == "Unknown" and itunes_pl.get("bundleShortVersionString"):
                        installed_ver = str(itunes_pl.get("bundleShortVersionString"))
            except Exception:
                pass

        rebrand_key = item.lower() if item.lower() in APP_REBRAND_MAP else BUNDLE_ID_REBRAND_MAP.get(bundle_id, "")
        rebrand_meta = APP_REBRAND_MAP.get(rebrand_key) if rebrand_key else None
        display_name = rebrand_meta["display_name"] if rebrand_meta else name_clean
        rebrand_tokens = set(rebrand_meta.get("tokens", [])) if rebrand_meta else set()

        mas_receipt_path = os.path.join(bundle_path, "Contents", "_MASReceipt")
        wrapper_mas_receipt = os.path.join(bundle_path, "WrappedBundle", "_MASReceipt")
        cask_info_check = resolve_cask_info(item, bundle_id)
        token_check = cask_info_check[0] if cask_info_check else None

        if os.path.exists(mas_receipt_path) or os.path.exists(wrapper_mas_receipt) or wrapper_mas_id is not None:
            install_method = "Mac App Store"
        elif (token_check and token_check in installed_casks) or (name_clean.lower() in installed_casks) or bool(rebrand_tokens & installed_casks):
            install_method = "Homebrew"
        else:
            install_method = "Manual / OS"

        if mas_outdated is not None and name_clean.lower() in mas_outdated:
            mas_info = mas_outdated[name_clean.lower()]
            status = "outdated"
            if is_marked_false_alarm(display_name, mas_info["installed"]) or is_marked_false_alarm(name_clean, mas_info["installed"]):
                status = "false_alarm"
            elif ignored_releases.get(display_name) == mas_info["latest"] or ignored_releases.get(name_clean) == mas_info["latest"]:
                status = "ignored"
            
            report_data.append({
                "name": display_name,
                "launch_name": name_clean,
                "installed": mas_info["installed"],
                "latest": mas_info["latest"],
                "status": status,
                "source": "Mac App Store",
                "install_method": install_method,
                "homepage": f"macappstore://apps.apple.com/app/id{mas_info['id']}",
                "mas_id": mas_info['id'],
                "bundle_id": bundle_id,
                "type": "gui"
            })
            continue

        # Mac App Store apps (verified via Contents/_MASReceipt or iOS Wrapper/iTunesMetadata.plist) are updated strictly
        # through the Mac App Store (`mas outdated`), not Homebrew Cask — comparing MAS bundles against Cask
        # produces false alarms when direct-download Cask builds roll out ahead of App Store review
        # (e.g. WhatsApp MAS 26.43.75 vs Homebrew Cask 26.44.12).
        if install_method == "Mac App Store":
            mas_app_id = mas_installed.get(name_clean.lower()) or wrapper_mas_id
            mas_homepage = f"macappstore://apps.apple.com/app/id{mas_app_id}" if mas_app_id else "macappstore://showUpdatesPage"
            report_data.append({
                "name": display_name,
                "launch_name": name_clean,
                "installed": installed_ver,
                "latest": installed_ver if mas_outdated is not None else "Unknown",
                "status": "up_to_date" if mas_outdated is not None else "unchecked",
                "source": "Mac App Store",
                "install_method": install_method,
                "homepage": mas_homepage,
                "mas_id": mas_app_id,
                "bundle_id": bundle_id,
                "type": "gui"
            })
            continue

        # Hermes Desktop (`com.nousresearch.hermes`): managed via `hermes update` (NousResearch Git),
        # not the community `hermes-desktop` cask which lags or mismatches local Electron builds (`0.0.0` / `0.0.1`).
        if bundle_id == "com.nousresearch.hermes":
            latest_ver = installed_ver
            status = "up_to_date"
            _, hermes_bin = find_cli_bin("hermes")
            if hermes_bin:
                try:
                    h_res = subprocess.run([hermes_bin, "--version"], capture_output=True, text=True, timeout=5)
                    h_out = h_res.stdout.strip()
                    if "Update available" in h_out:
                        latest_ver = "Update Available"
                        status = "outdated"
                except Exception:
                    pass
            elif installed_ver in ("0.0.0", "0.0.1"):
                installed_ver = "Local Build"
                latest_ver = "Local Build"
            if status == "outdated":
                if is_marked_false_alarm(display_name, installed_ver) or is_marked_false_alarm(name_clean, installed_ver):
                    status = "false_alarm"
                elif ignored_releases.get(display_name) == latest_ver or ignored_releases.get(name_clean) == latest_ver:
                    status = "ignored"
            report_data.append({
                "name": display_name,
                "launch_name": name_clean,
                "installed": installed_ver,
                "latest": latest_ver,
                "status": status,
                "source": "NousResearch Git",
                "install_method": install_method,
                "homepage": "https://github.com/NousResearch/hermes-agent",
                "mas_id": mas_installed.get(name_clean.lower()),
                "bundle_id": bundle_id,
                "type": "gui"
            })
            continue

        cask_info = resolve_cask_info(item, bundle_id)
        if cask_info:
            token, latest_raw, homepage = cask_info
            latest_ver = latest_raw.split(',')[0].split('-')[0]
            source_label = f"Homebrew Cask ({token})"
            if rebrand_meta:
                source_label = f"Homebrew Cask ({token} · Rebranded)"
            
            if latest_ver == "latest":
                report_data.append({
                    "name": display_name,
                    "launch_name": name_clean,
                    "installed": installed_ver,
                    "latest": "Latest",
                    "status": "up_to_date",
                    "source": "System/Web",
                    "install_method": install_method,
                    "homepage": homepage,
                    "mas_id": mas_installed.get(name_clean.lower()),
                    "bundle_id": bundle_id,
                    "type": "gui"
                })
                continue

            # Upgrade installed_ver to CFBundleVersion when CFBundleVersion records the full dotted build string
            # that matches Homebrew Cask's format (e.g. Zoom 7.2.5.90525, Microsoft Office 16.114.26110224,
            # Google Drive 133.0.2, Google Earth Pro 7.3.7.1327, 4K Video Downloader+ 26.3.5).
            p_bver = parse_version(bundle_ver)
            p_inst_initial = parse_version(installed_ver)
            p_late_initial = parse_version(latest_ver)
            if p_bver and p_inst_initial and p_late_initial:
                if bundle_id == "us.zoom.xos" or (
                    bundle_id.startswith("com.microsoft.") and len(p_bver) == len(p_late_initial) and p_bver[:2] == p_inst_initial[:2]
                ) or (
                    len(p_bver) > len(p_inst_initial) and len(p_bver) == len(p_late_initial) and p_bver[:len(p_inst_initial)] == p_inst_initial
                ):
                    installed_ver = bundle_ver

            # Brave Browser (`com.brave.Browser`) prepends the Chromium major version onto CFBundleShortVersionString
            # (e.g. 156.1.98.63 for Brave 1.98.63, while Homebrew Cask reports 1.98.63.0).
            if bundle_id == "com.brave.Browser":
                p_brave = parse_version(installed_ver)
                if len(p_brave) == 4 and p_brave[0] > 100 and p_late_initial and p_brave[1] == p_late_initial[0]:
                    installed_ver = ".".join(str(x) for x in p_brave[1:])

            p_inst = parse_version(installed_ver)
            p_late = parse_version(latest_ver)

            # If a Homebrew Cask points to an older/legacy release line than the installed app (e.g. Loom 2.0.20 vs
            # legacy cask 0.383.1, or Domzilla Caffeine 1.6.4 vs 2010 Lighthead cask 1.1.4) and the app bundle defines
            # an active Sparkle SUFeedURL, check the app's own Sparkle feed instead!
            if p_inst and p_late and p_late < p_inst and sparkle_feed_url:
                sparkle_latest = check_sparkle_appcast_update(sparkle_feed_url, installed_ver)
                if parse_version(sparkle_latest) >= p_inst:
                    latest_ver = sparkle_latest
                    p_late = parse_version(latest_ver)
                    source_label = "Sparkle Appcast Feed"

            # 4K Video Downloader+ (`com.openmedia.4kvideodownloaderplus`): OpenMedia may publish a newer
            # website DMG (tracked by Homebrew Cask, e.g. 26.4.0) before updating the app's own appcast
            # feed (`dl.4kdownload.com/app/appcast/videodownloaderplus.xml`). For manual installs updated
            # in-app, use the official appcast feed so users are not alerted for unavailable updates.
            if install_method != "Homebrew" and (bundle_id == "com.openmedia.4kvideodownloaderplus" or name_clean.lower() == "4k video downloader+"):
                appcast_latest = check_4kdownload_appcast_update("https://dl.4kdownload.com/app/appcast/videodownloaderplus.xml")
                p_appcast = parse_version(appcast_latest) if appcast_latest else []
                if p_appcast:
                    latest_ver = installed_ver if (p_inst and p_appcast < p_inst) else appcast_latest
                    p_late = parse_version(latest_ver)
                    source_label = "4K Download Appcast"
            
            if p_inst and p_late:
                orig_inst_len = len(p_inst)
                orig_late_len = len(p_late)
                # Pad to same length to fix format mismatches (e.g. Opera 133.0 vs 133.0.5932.60)
                max_len = max(orig_inst_len, orig_late_len)
                p_inst_padded = p_inst + [0] * (max_len - orig_inst_len)
                p_late_padded = p_late + [0] * (max_len - orig_late_len)
                
                # If the app's version metadata only records a shorter prefix (e.g. Android Studio 2026.2.2 vs cask 2026.2.2.8)
                # and all shared leading segments match, treat the sub-build suffix as matching the installed release.
                if orig_inst_len >= 2 and orig_late_len > orig_inst_len and p_inst[:orig_inst_len] == p_late[:orig_inst_len]:
                    status = "up_to_date"
                elif p_late_padded > p_inst_padded:
                    # Only include apps here whose Info.plist version stays frozen while auto-updating internally
                    # or whose upstream auto-update channel lags behind Homebrew Cask on minor patch bumps.
                    # Descript's Electron shell stamps 2.22.1 in Info.plist while its web/app engine (114.x) updates internally.
                    # Discord updates its internal module bundle on launch while Info.plist (0.0.420 vs 0.0.421) lags 1 build behind Cask.
                    auto_updaters = {'opera', 'grok bot', 'descript', 'discord'}
                    if name_clean.lower() in auto_updaters:
                        # For Descript, keep showing the actual bundle shell version or align cleanly without false alarm
                        if name_clean.lower() != 'descript':
                            installed_ver = latest_ver
                        else:
                            latest_ver = installed_ver
                        status = "up_to_date"
                    # Xmind 26.x -> 27.x: Xmind's in-app updater keeps 26.x on its maintenance branch (26.05.01107)
                    # and does not auto-upgrade across major year-version jumps unless manually installed.
                    elif name_clean.lower() == 'xmind' and p_inst[0] < p_late[0]:
                        status = "up_to_date"
                    # The public feed identifies a build, but cannot identify this device's cohort.
                    elif different_same_day_build(name_clean, bundle_id, p_inst_padded, p_late_padded):
                        status = "unchecked"
                        source_label += " (same-day catalog build; device eligibility unverified)"
                    # Google Drive (`com.google.drivefs`): Homebrew Cask (`google-drive`) tracks Google's 5% staged
                    # rollout DMG (`dl.google.com/drive-file-stream/5-percent/GoogleDrive.dmg`), while GoogleUpdater's
                    # `Stable` cohort rolls out major/minor updates in phased rings (e.g. 133.0.2 vs 134.0.1).
                    elif drive_rollout_unverified(name_clean, bundle_id, p_inst_padded, p_late_padded):
                        source_label += " (staged rollout; device eligibility unverified)"
                        status = "unchecked"
                    # Google Earth Pro (`com.Google.GoogleEarthPro`): Homebrew Cask (`google-earth-pro`) tracks
                    # Google's direct DMG immediately (e.g. 7.3.7.1463), while GoogleUpdater rolls out updates
                    # in staged Omaha cohorts (e.g. 10% 'External updates') for Manual / OS installs.
                    elif google_earth_rollout_unverified(name_clean, bundle_id, p_inst_padded, p_late_padded, install_method):
                        source_label += " (staged rollout; device eligibility unverified)"
                        status = "unchecked"
                    else:
                        status = "outdated"
                        if is_marked_false_alarm(display_name, installed_ver) or is_marked_false_alarm(name_clean, installed_ver):
                            status = "false_alarm"
                        elif ignored_releases.get(display_name) == latest_ver or ignored_releases.get(name_clean) == latest_ver:
                            status = "ignored"
                else:
                    status = "up_to_date"
            else:
                status = "up_to_date"

            report_data.append({
                "name": display_name,
                "launch_name": name_clean,
                "installed": installed_ver,
                "latest": latest_ver,
                "status": status,
                "source": source_label,
                "install_method": install_method,
                "homepage": homepage,
                "mas_id": mas_installed.get(name_clean.lower()),
                "bundle_id": bundle_id,
                "type": "gui"
            })
        elif bundle_id == "com.mothsoftware.mailarchiverx" or name_clean.lower() == "mail archiver x":
            latest_ver = check_mothsoftware_kaju_update(installed_ver)
            p_inst = parse_version(installed_ver)
            p_late = parse_version(latest_ver)
            status = "up_to_date"
            if p_inst and p_late:
                max_len = max(len(p_inst), len(p_late))
                p_inst.extend([0] * (max_len - len(p_inst)))
                p_late.extend([0] * (max_len - len(p_late)))
                if p_late > p_inst:
                    status = "outdated"
                    if is_marked_false_alarm(display_name, installed_ver) or is_marked_false_alarm(name_clean, installed_ver):
                        status = "false_alarm"
                    elif ignored_releases.get(display_name) == latest_ver or ignored_releases.get(name_clean) == latest_ver:
                        status = "ignored"
            report_data.append({
                "name": display_name,
                "launch_name": name_clean,
                "installed": installed_ver,
                "latest": latest_ver,
                "status": status,
                "source": "Moth Software Feed",
                "install_method": install_method,
                "homepage": "https://www.mothsoftware.com",
                "mas_id": mas_installed.get(name_clean.lower()),
                "bundle_id": bundle_id,
                "type": "gui"
            })
        elif bundle_id == "com.liederdigital.appmechanic" or name_clean.lower() == "app mechanic":
            latest_ver = check_app_mechanic_github_update(installed_ver)
            p_inst = parse_version(installed_ver)
            p_late = parse_version(latest_ver)
            status = "up_to_date"
            if p_inst and p_late:
                max_len = max(len(p_inst), len(p_late))
                p_inst.extend([0] * (max_len - len(p_inst)))
                p_late.extend([0] * (max_len - len(p_late)))
                if p_late > p_inst:
                    status = "outdated"
                    if is_marked_false_alarm(display_name, installed_ver) or is_marked_false_alarm(name_clean, installed_ver):
                        status = "false_alarm"
                    elif ignored_releases.get(display_name) == latest_ver or ignored_releases.get(name_clean) == latest_ver:
                        status = "ignored"
            report_data.append({
                "name": display_name,
                "launch_name": name_clean,
                "installed": installed_ver,
                "latest": latest_ver,
                "status": status,
                "source": "GitHub Releases",
                "install_method": install_method,
                "homepage": "https://github.com/liederdigital/app-mechanic/releases/latest",
                "mas_id": None,
                "bundle_id": bundle_id,
                "type": "gui"
            })
        else:
            latest_ver = installed_ver
            status = "up_to_date"
            if bundle_id.startswith("com.adobe."):
                source_label = "Managed via Adobe Creative Cloud Desktop"
            elif (
                bundle_id.startswith("com.apple.")
                or bundle_id.startswith("com.google.drivefs.shortcuts")
                or bundle_id in ("org.python.IDLE", "org.pqrs.Karabiner-EventViewer")
            ):
                source_label = "Managed by macOS / Parent App"
            else:
                source_label = "Self-Managed (Check in-app for updates)"
            homepage = rebrand_meta["rebrand_url"] if rebrand_meta else ""

            if sparkle_feed_url:
                latest_ver = check_sparkle_appcast_update(sparkle_feed_url, installed_ver)
                source_label = "Sparkle Appcast Feed"
            elif bundle_id == "com.mediahuman.Video Converter" or name_clean.lower() == "mediahuman video converter":
                try:
                    ctx_mh = catalog_tls_context()
                    req_mh = urllib.request.Request("https://www.mediahuman.net/files/VideoConverter2.xml", headers={"User-Agent": "AppMechanic-macOS/1.0"})
                    with urllib.request.urlopen(req_mh, timeout=5, context=ctx_mh) as resp_mh:
                        xml_mh = resp_mh.read().decode("utf-8", "ignore")
                    m_mh = re.search(r"<current>\s*([0-9]+(?:\.[0-9]+)+)\s*</current>", xml_mh)
                    if m_mh:
                        latest_ver = m_mh.group(1)
                    source_label = "MediaHuman Feed"
                    homepage = "https://www.mediahuman.com/video-converter/"
                except Exception:
                    pass
            else:
                eu_info = check_electron_updater_feed(bundle_path, installed_ver)
                if eu_info:
                    latest_ver, source_label, eu_hp = eu_info
                    if not homepage:
                        homepage = eu_hp

            p_inst = parse_version(installed_ver)
            p_late = parse_version(latest_ver)
            if p_inst and p_late:
                max_len = max(len(p_inst), len(p_late))
                p_inst_padded = p_inst + [0] * (max_len - len(p_inst))
                p_late_padded = p_late + [0] * (max_len - len(p_late))
                if p_late_padded > p_inst_padded:
                    status = "outdated"
                    if is_marked_false_alarm(display_name, installed_ver) or is_marked_false_alarm(name_clean, installed_ver):
                        status = "false_alarm"
                    elif ignored_releases.get(display_name) == latest_ver or ignored_releases.get(name_clean) == latest_ver:
                        status = "ignored"

            report_data.append({
                "name": display_name,
                "launch_name": name_clean,
                "installed": installed_ver,
                "latest": latest_ver,
                "status": status,
                "source": source_label,
                "install_method": install_method,
                "homepage": homepage,
                "mas_id": mas_installed.get(name_clean.lower()),
                "bundle_id": bundle_id,
                "type": "gui"
            })
            
    # Pro-Only: Scan CLI tools & AI Agents (NPM, Pipx, uv, Homebrew Formulae, Claude Code, Grok, Meta Muse, Codex, Hermes, OpenClaw, Antigravity)
    if is_pro_unlocked():
        cli_items = []
        ai_tools = get_ai_cli_tools()
        cli_items.extend(ai_tools)
        ai_covered = {"mistral-vibe", "kimi-cli", "aider-chat", "letta", "openhands-ai", "@anthropic-ai/claude-code", "@openai/codex", "@google/gemini-cli", "@sourcegraph/amp", "@opencode/cli", "opencode-ai", "@qwen-code/qwen-code", "cline", "@kilocode/cli", "@mariozechner/pi-coding-agent", "@github/copilot", "openclaw"}
        for t in get_uv_tools():
            if t["name"] not in ai_covered:
                cli_items.extend([t])
        for t in get_npm_tools():
            if t["name"] not in ai_covered:
                cli_items.extend([t])
        for t in get_pipx_tools():
            if t["name"] not in ai_covered:
                cli_items.extend([t])
        cli_items.extend(get_brew_formulae())
        existing_cli_names = {item["name"] for item in cli_items}
        cli_items.extend(check_macos_bash(existing_cli_names))
        for item in cli_items:
            if item["status"] == "outdated":
                if is_marked_false_alarm(item["name"], item["installed"]):
                    item["status"] = "false_alarm"
                elif ignored_releases.get(item["name"]) == item["latest"] or (
                    item["name"] == "bash" and "(macOS)" in item.get("installed", "") and item["name"] in ignored_releases
                ):
                    item["status"] = "ignored"
        report_data.extend(cli_items)

    cached_scan_data = report_data
    last_scan_time = datetime.now().strftime("%B %d, %Y at %I:%M %p")
    
    total = len(report_data)
    outdated = sum(1 for x in report_data if x["status"] == "outdated")
    ignored = sum(1 for x in report_data if x["status"] == "ignored")
    up_to_date = sum(x["status"] in {"up_to_date", "false_alarm"} for x in report_data)
    healthy = up_to_date + ignored
    verified_total = healthy + outdated
    pct = round((healthy / verified_total) * 100, 1) if verified_total > 0 else 0
    
    save_history({
        "timestamp": last_scan_time,
        "percentage": pct,
        "up_to_date_count": up_to_date,
        "outdated_count": outdated,
        "ignored_count": ignored
    })
    
    return report_data

def get_macos_update_available():
    try:
        import plistlib
        import subprocess
        output = subprocess.check_output(['plutil', '-convert', 'xml1', '-o', '-', '/Library/Preferences/com.apple.SoftwareUpdate.plist'], stderr=subprocess.DEVNULL)
        plist = plistlib.loads(output)
        updates = plist.get('RecommendedUpdates', [])
        for update in updates:
            version = update.get('Display Version') or update.get('Display Name')
            if version:
                return f'<span class="status-badge status-outdated" style="margin-left: 0.5rem; padding: 0.15rem 0.5rem; font-size: 0.7rem; display: inline-flex; animation: none; vertical-align: middle;">Update Available: {version}</span>'
    except Exception:
        pass
    return ''

def get_html_content():
    total = len(cached_scan_data)
    outdated = sum(1 for x in cached_scan_data if x["status"] == "outdated")
    ignored = sum(1 for x in cached_scan_data if x["status"] == "ignored")
    up_to_date = sum(x["status"] in {"up_to_date", "false_alarm"} for x in cached_scan_data)
    healthy = up_to_date + ignored
    verified_total = healthy + outdated
    pct = round((healthy / verified_total) * 100, 1) if verified_total > 0 else 0
    stroke_offset = 226 - (226 * pct / 100)
    mac_os_version = platform.mac_ver()[0]
    mac_os_update_badge = get_macos_update_available()

    template = """<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>App Mechanic</title>
    <link rel="preconnect" href="https://fonts.googleapis.com">
    <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
    <link href="https://fonts.googleapis.com/css2?family=Outfit:wght@300;400;500;600;700&family=Plus+Jakarta+Sans:wght@300;400;500;600;700&display=swap" rel="stylesheet">
    <style>
        :root {
            --bg-color: #0b0f19;
            --card-bg: rgba(20, 26, 46, 0.4);
            --card-border: rgba(255, 255, 255, 0.08);
            --text-primary: #f8fafc;
            --text-secondary: #94a3b8;
            --accent-green: #10b981;
            --accent-green-glow: rgba(16, 185, 129, 0.15);
            --accent-red: #f43f5e;
            --accent-red-glow: rgba(244, 63, 94, 0.15);
            --accent-blue: #3b82f6;
            --accent-purple: #8b5cf6;
        }

        * {
            box-sizing: border-box;
            margin: 0;
            padding: 0;
        }

        body {
            font-family: 'Plus Jakarta Sans', -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
            background-color: var(--bg-color);
            color: var(--text-primary);
            min-height: 100vh;
            padding: 2.5rem 1.5rem;
            background-image: 
                radial-gradient(circle at 10% 20%, rgba(139, 92, 246, 0.08) 0%, transparent 40%),
                radial-gradient(circle at 90% 80%, rgba(59, 130, 246, 0.08) 0%, transparent 40%);
            background-attachment: fixed;
        }

        .container {
            max-width: 1320px;
            margin: 0 auto;
        }

        header {
            display: flex;
            justify-content: space-between;
            align-items: center;
            margin-bottom: 2.5rem;
            flex-wrap: wrap;
            gap: 1.5rem;
        }

        .title-area h1 {
            font-family: 'Outfit', sans-serif;
            font-size: 2.2rem;
            font-weight: 700;
            background: linear-gradient(135deg, #fff 30%, #a5b4fc 100%);
            -webkit-background-clip: text;
            -webkit-text-fill-color: transparent;
            margin-bottom: 0.25rem;
        }

        .title-area p {
            color: var(--text-secondary);
            font-size: 0.95rem;
        }

        .header-actions {
            display: flex;
            align-items: center;
            gap: 1rem;
        }

        .scan-time {
            background: var(--card-bg);
            border: 1px solid var(--card-border);
            padding: 0.6rem 1.2rem;
            border-radius: 12px;
            font-size: 0.85rem;
            color: var(--text-secondary);
            display: flex;
            align-items: center;
            gap: 0.5rem;
            backdrop-filter: blur(10px);
        }

        /* Refresh Button */
        .refresh-btn {
            background: linear-gradient(135deg, var(--accent-blue) 0%, var(--accent-purple) 100%);
            border: none;
            color: white;
            padding: 0.65rem 1.4rem;
            border-radius: 12px;
            font-size: 0.85rem;
            font-weight: 600;
            cursor: pointer;
            display: flex;
            align-items: center;
            gap: 0.6rem;
            box-shadow: 0 4px 20px rgba(59, 130, 246, 0.3);
            transition: all 0.3s ease;
        }

        .refresh-btn:hover:not(:disabled) {
            transform: translateY(-2px);
            box-shadow: 0 6px 24px rgba(59, 130, 246, 0.45);
        }

        .refresh-btn:disabled {
            opacity: 0.6;
            cursor: not-allowed;
        }

        .spinner {
            width: 16px;
            height: 16px;
            border: 2px solid rgba(255, 255, 255, 0.3);
            border-radius: 50%;
            border-top-color: white;
            display: none;
            animation: spin 0.8s linear infinite;
        }

        .refresh-btn.loading .spinner {
            display: block;
        }
        .refresh-btn.loading .btn-icon {
            display: none;
        }

        @keyframes spin {
            to { transform: rotate(360deg); }
        }

        /* Stats Cards */
        .stats-grid {
            display: grid;
            grid-template-columns: repeat(auto-fit, minmax(240px, 1fr));
            gap: 1.5rem;
            margin-bottom: 2.5rem;
        }

        .stat-card {
            background: var(--card-bg);
            border: 1px solid var(--card-border);
            border-radius: 20px;
            padding: 1.8rem;
            display: flex;
            align-items: center;
            justify-content: space-between;
            position: relative;
            overflow: hidden;
            backdrop-filter: blur(16px);
            transition: transform 0.3s cubic-bezier(0.4, 0, 0.2, 1), border-color 0.3s;
        }

        .stat-card:hover {
            transform: translateY(-4px);
            border-color: rgba(255, 255, 255, 0.15);
        }

        .stat-info h3 {
            color: var(--text-secondary);
            font-size: 0.9rem;
            font-weight: 500;
            margin-bottom: 0.5rem;
            text-transform: uppercase;
            letter-spacing: 0.05em;
        }

        .stat-info .stat-value {
            font-family: 'Outfit', sans-serif;
            font-size: 2.5rem;
            font-weight: 700;
        }

        .stat-progress-ring {
            position: relative;
            width: 80px;
            height: 80px;
        }

        .stat-progress-ring svg {
            transform: rotate(-90deg);
        }

        .progress-ring-circle-bg {
            fill: none;
            stroke: rgba(255, 255, 255, 0.05);
            stroke-width: 6;
        }

        .progress-ring-circle {
            fill: none;
            stroke: var(--accent-green);
            stroke-width: 6;
            stroke-linecap: round;
            stroke-dasharray: 226;
            stroke-dashoffset: {{STROKE_OFFSET}};
            transition: stroke-dashoffset 0.8s cubic-bezier(0.4, 0, 0.2, 1);
        }

        .progress-percent-label {
            position: absolute;
            top: 50%;
            left: 50%;
            transform: translate(-50%, -50%);
            font-family: 'Outfit', sans-serif;
            font-weight: 600;
            font-size: 0.95rem;
        }

        .stat-icon {
            width: 48px;
            height: 48px;
            border-radius: 12px;
            display: flex;
            align-items: center;
            justify-content: center;
            font-size: 1.5rem;
        }

        .icon-up-to-date {
            background: var(--accent-green-glow);
            color: var(--accent-green);
        }

        .icon-outdated {
            background: var(--accent-red-glow);
            color: var(--accent-red);
        }

        /* History Section */
        .history-panel {
            background: var(--card-bg);
            border: 1px solid var(--card-border);
            border-radius: 20px;
            padding: 1.5rem;
            margin-bottom: 2.5rem;
            backdrop-filter: blur(16px);
        }
        .history-header {
            color: var(--text-secondary);
            font-size: 0.9rem;
            font-weight: 500;
            text-transform: uppercase;
            letter-spacing: 0.05em;
            margin-bottom: 1rem;
        }
        .history-list {
            max-height: 160px;
            overflow-y: auto;
            padding-right: 0.5rem;
        }
        .history-list::-webkit-scrollbar {
            width: 6px;
        }
        .history-list::-webkit-scrollbar-track {
            background: rgba(255, 255, 255, 0.02);
            border-radius: 4px;
        }
        .history-list::-webkit-scrollbar-thumb {
            background: rgba(255, 255, 255, 0.1);
            border-radius: 4px;
        }
        .history-item {
            display: flex;
            justify-content: space-between;
            padding: 0.75rem 0;
            border-bottom: 1px solid rgba(255, 255, 255, 0.03);
            font-size: 0.85rem;
            color: var(--text-secondary);
        }
        .history-item:last-child {
            border-bottom: none;
        }
        .history-pct {
            font-weight: 600;
            color: var(--text-primary);
        }
        .history-up {
            color: var(--accent-green);
        }

        /* Table & Controls Section */
        .dashboard-main {
            background: var(--card-bg);
            border: 1px solid var(--card-border);
            border-radius: 24px;
            padding: 1.5rem;
            backdrop-filter: blur(16px);
        }

        .controls {
            display: flex;
            justify-content: space-between;
            align-items: center;
            margin-bottom: 1.5rem;
            gap: 1rem;
            flex-wrap: wrap;
        }

        .search-wrapper {
            position: relative;
            flex: 1;
            max-width: 400px;
        }

        .search-input {
            width: 100%;
            background: rgba(15, 23, 42, 0.6);
            border: 1px solid var(--card-border);
            padding: 0.75rem 1rem 0.75rem 2.5rem;
            border-radius: 12px;
            color: var(--text-primary);
            font-size: 0.9rem;
            transition: border-color 0.2s, box-shadow 0.2s;
        }

        .search-input:focus {
            border-color: var(--accent-blue);
            outline: none;
            box-shadow: 0 0 0 3px rgba(59, 130, 246, 0.15);
        }

        .search-icon {
            position: absolute;
            left: 0.9rem;
            top: 50%;
            transform: translateY(-50%);
            color: var(--text-secondary);
            pointer-events: none;
        }

        .filter-buttons {
            display: flex;
            gap: 0.5rem;
            flex-wrap: wrap;
        }

        .btn {
            background: rgba(255, 255, 255, 0.03);
            border: 1px solid var(--card-border);
            color: var(--text-secondary);
            padding: 0.6rem 1.1rem;
            border-radius: 12px;
            font-size: 0.85rem;
            cursor: pointer;
            transition: all 0.2s;
            font-weight: 500;
        }

        .btn:hover {
            background: rgba(255, 255, 255, 0.08);
            color: var(--text-primary);
        }

        .btn.active {
            background: #245bc4;
            border-color: var(--accent-blue);
            color: white;
            box-shadow: 0 4px 12px rgba(59, 130, 246, 0.25);
        }

        /* App Table */
        .table-responsive {
            overflow: visible;
            border-radius: 14px;
        }

        table {
            width: 100%;
            border-collapse: collapse;
            text-align: left;
            font-size: 0.9rem;
            table-layout: fixed;
        }

        @media (max-width: 900px) {
            .table-responsive {
                overflow-x: auto;
            }
            table {
                min-width: 780px;
            }
        }

        th {
            background: rgba(15, 23, 42, 0.4);
            padding: 0.7rem 0.6rem;
            color: var(--text-secondary);
            font-weight: 600;
            border-bottom: 1px solid var(--card-border);
            text-transform: uppercase;
            font-size: 0.75rem;
            letter-spacing: 0.05em;
            white-space: nowrap;
        }

        td {
            padding: 0.7rem 0.6rem;
            border-bottom: 1px solid rgba(255, 255, 255, 0.03);
            vertical-align: middle;
        }

        tr:last-child td {
            border-bottom: none;
        }

        tr {
            transition: background-color 0.15s;
        }

        tr:hover {
            background-color: rgba(255, 255, 255, 0.015);
        }

        .app-name-cell {
            font-weight: 600;
            color: var(--text-primary);
            display: flex;
            align-items: center;
            gap: 0.55rem;
            min-width: 0;
        }

        .app-name-text {
            min-width: 0;
            overflow-wrap: anywhere;
            word-break: break-word;
            line-height: 1.35;
        }

        .active-browser-tag {
            display: inline-flex;
            align-items: center;
            margin-left: 0.35rem;
            padding: 0.1rem 0.45rem;
            border-radius: 999px;
            font-size: 0.66rem;
            font-weight: 600;
            letter-spacing: 0.02em;
            color: #93c5fd;
            background: rgba(59, 130, 246, 0.16);
            border: 1px solid rgba(59, 130, 246, 0.35);
            vertical-align: middle;
            white-space: nowrap;
        }

        .version-cell {
            display: flex;
            flex-wrap: wrap;
            align-items: baseline;
            gap: 0.15rem 0.35rem;
            font-family: monospace;
            font-size: 0.82rem;
            line-height: 1.35;
            color: var(--text-secondary);
            min-width: 0;
        }

        .version-token {
            max-width: 100%;
            overflow: hidden;
            text-overflow: ellipsis;
            white-space: nowrap;
        }

        .version-latest-wrap {
            display: inline-flex;
            align-items: baseline;
            gap: 0.35rem;
            max-width: 100%;
            min-width: 0;
        }

        .status-badge {
            display: inline-flex;
            align-items: center;
            gap: 0.35rem;
            padding: 0.3rem 0.65rem;
            border-radius: 20px;
            font-size: 0.74rem;
            font-weight: 600;
            letter-spacing: 0.02em;
            white-space: nowrap;
            max-width: 100%;
        }

        .status-up_to_date {
            background: var(--accent-green-glow);
            color: var(--accent-green);
        }

        .status-ignored {
            background: rgba(234, 179, 8, 0.15);
            color: #eab308;
        }

        .status-unchecked {
            background: rgba(148, 163, 184, 0.14);
            color: #cbd5e1;
            border: 1px solid rgba(148, 163, 184, 0.28);
        }

        .status-false_alarm {
            background: var(--accent-green-glow);
            color: var(--accent-green);
            border: 1px dashed rgba(16, 185, 129, 0.45);
            white-space: normal;
            line-height: 1.25;
        }

        .status-outdated {
            background: var(--accent-red-glow);
            color: var(--accent-red);
            animation: pulse-border 2s infinite;
        }

        .source-tag {
            background: rgba(255, 255, 255, 0.05);
            padding: 0.25rem 0.5rem;
            border-radius: 6px;
            font-size: 0.74rem;
            color: var(--text-secondary);
            font-family: monospace;
            white-space: nowrap;
        }

        .action-btn {
            background: rgba(255, 255, 255, 0.05);
            border: 1px solid var(--card-border);
            color: var(--text-primary);
            padding: 0.3rem 0.6rem;
            border-radius: 8px;
            font-size: 0.74rem;
            font-weight: 600;
            cursor: pointer;
            text-decoration: none;
            display: inline-flex;
            align-items: center;
            gap: 0.35rem;
            white-space: nowrap;
            transition: all 0.2s;
        }

        .action-btn:hover {
            background: rgba(255, 255, 255, 0.1);
            border-color: rgba(255, 255, 255, 0.2);
        }

        .action-cell {
            display: flex;
            gap: 0.4rem;
            align-items: center;
            min-width: 0;
        }

        .custom-tooltip-wrapper {
            display: inline-flex;
            align-items: center;
            gap: 0.35rem;
            position: relative;
        }

        .tooltip-icon {
            display: inline-flex;
            align-items: center;
            justify-content: center;
            width: 14px;
            height: 14px;
            border-radius: 50%;
            background: rgba(255, 255, 255, 0.15);
            color: var(--text-primary);
            font-size: 9px;
            font-weight: bold;
            cursor: pointer;
            transition: background 0.2s;
        }

        .tooltip-icon:hover {
            background: rgba(255, 255, 255, 0.3);
        }

        .tooltip-popup {
            display: none;
            background: rgba(15, 23, 42, 0.95);
            color: #fff;
            text-align: center;
            padding: 0.4rem 0.6rem;
            border-radius: 6px;
            border: 1px solid rgba(255,255,255,0.1);
            position: absolute;
            z-index: 100;
            bottom: calc(100% + 8px);
            left: 50%;
            transform: translateX(-50%);
            width: max-content;
            max-width: 280px;
            white-space: normal;
            font-size: 0.75rem;
            pointer-events: none;
            box-shadow: 0 4px 12px rgba(0,0,0,0.5);
            font-family: monospace;
        }

        /* Triangle pointer for tooltip */
        .tooltip-popup::after {
            content: "";
            position: absolute;
            top: 100%;
            left: 50%;
            margin-left: -5px;
            border-width: 5px;
            border-style: solid;
            border-color: rgba(15, 23, 42, 0.95) transparent transparent transparent;
        }

        .tooltip-popup.tooltip-right {
            left: auto;
            right: 0;
            transform: none;
            white-space: nowrap;
        }

        .tooltip-popup.tooltip-right::after {
            left: auto;
            right: 10px;
            margin-left: 0;
        }

        .custom-tooltip-wrapper:hover .tooltip-popup {
            display: block;
        }

        @keyframes pulse-border {
            0%, 100% {
                box-shadow: 0 0 0 0 rgba(244, 63, 94, 0.2);
            }
            50% {
                box-shadow: 0 0 0 4px rgba(244, 63, 94, 0);
            }
        }

        @media (max-width: 768px) {
            body {
                padding: 1.5rem 1rem;
            }
            header {
                flex-direction: column;
                align-items: flex-start;
            }
            .controls {
                flex-direction: column;
                align-items: stretch;
            }
            .search-wrapper {
                max-width: 100%;
            }
        }
    </style>
</head>
<body>
    <div class="container">
        <div style="text-align: right; font-size: 0.85rem; color: var(--text-secondary); margin-bottom: 0.5rem;">
            Need help? Contact <a href="mailto:appsupport@liederdigital.com" style="color: inherit; text-decoration: underline;">appsupport@liederdigital.com</a>
        </div>
        <header>
            <div class="title-area">
                <div style="display: flex; align-items: center; gap: 0.75rem; flex-wrap: wrap; margin-bottom: 0.25rem;">
                    <h1 style="margin-bottom: 0;">App Mechanic</h1>
                    <button onclick="openSelfUpdateModal()" title="View version &amp; how to update App Mechanic" style="background: rgba(59, 130, 246, 0.14); border: 1px solid rgba(59, 130, 246, 0.35); color: #93c5fd; padding: 0.28rem 0.7rem; border-radius: 999px; font-size: 0.82rem; font-weight: 600; font-family: monospace; cursor: pointer; display: inline-flex; align-items: center; gap: 0.35rem; transition: all 0.2s;">
                        <span>v{{APP_VERSION}}</span>
                        <span style="opacity: 0.75; font-family: sans-serif; font-size: 0.75rem;">ℹ️ How to Update</span>
                    </button>
                    <button id="header-update-pill" onclick="openSelfUpdateModal()" style="display: none; background: rgba(244, 63, 94, 0.18); border: 1px solid rgba(244, 63, 94, 0.5); color: #fda4af; padding: 0.28rem 0.75rem; border-radius: 999px; font-size: 0.8rem; font-weight: 600; cursor: pointer; align-items: center; gap: 0.35rem;">
                        <span>🔴 Update Available (<span id="header-latest-ver">New</span>) — How to Update</span>
                    </button>
                </div>
                <p>Track updates and versions of all your applications | macOS {{MAC_OS}}{{MAC_OS_UPDATE_BADGE}}</p>
            </div>
            <div class="header-actions">
                <div class="scan-time">
                    <span>⚡</span> Last Scanned: <span id="lblScanTime">Loading...</span>
                </div>
                <button id="btnRefresh" class="refresh-btn" onclick="triggerRefresh()">
                    <span class="btn-icon">🔄</span>
                    <span class="spinner"></span>
                    <span>Scan Now</span>
                </button>
                <button id="btnQuit" class="btn" style="background: rgba(244, 63, 94, 0.1); border-color: rgba(244, 63, 94, 0.3); color: var(--accent-red); display: flex; align-items: center; gap: 0.5rem;" onclick="quitServer()">
                    <span>🛑 Quit</span>
                </button>
            </div>
        </header>

        <!-- Stats Section -->
        <div class="stats-grid">
            <div class="stat-card">
                <div class="stat-info">
                    <h3>Overall Status</h3>
                    <div class="stat-value" id="lblOverallPct">{{PCT}}%</div>
                </div>
                <div class="stat-progress-ring">
                    <svg width="80" height="80">
                        <circle class="progress-ring-circle-bg" cx="40" cy="40" r="36" />
                        <circle class="progress-ring-circle" id="progressRingCircle" cx="40" cy="40" r="36" />
                    </svg>
                    <div class="progress-percent-label" id="lblProgressRingText">{{PCT}}%</div>
                </div>
            </div>

            <div class="stat-card">
                <div class="stat-info">
                    <h3>Up To Date</h3>
                    <div class="stat-value" id="lblUpToDateCount" style="color: var(--accent-green);">{{UP_TO_DATE}}</div>
                </div>
                <div class="stat-icon icon-up-to-date">
                    <span>🟢</span>
                </div>
            </div>

            <div class="stat-card">
                <div class="stat-info">
                    <h3>Updates Pending</h3>
                    <div class="stat-value" id="lblOutdatedCount" style="color: var(--accent-red);">{{OUTDATED}}</div>
                </div>
                <div class="stat-icon icon-outdated">
                    <span>🔴</span>
                </div>
            </div>

            <div class="stat-card">
                <div class="stat-info">
                    <h3>Ignored</h3>
                    <div class="stat-value" id="lblIgnoredCount" style="color: #eab308;">{{IGNORED}}</div>
                </div>
                <div class="stat-icon" style="background: rgba(234, 179, 8, 0.1); color: #eab308; width: 48px; height: 48px; border-radius: 12px; display: flex; align-items: center; justify-content: center; font-size: 1.5rem;">
                    <span>🟡</span>
                </div>
            </div>
        </div>

        <!-- History Section -->
        <div class="history-panel">
            <h3 class="history-header">Recent Scan History</h3>
            <div class="history-list" id="historyList">
                <!-- Populated by JS -->
            </div>
        </div>

        <!-- Main Section -->
        <div class="dashboard-main">
            <div class="controls">
                <div class="search-wrapper">
                    <span class="search-icon">🔍</span>
                    <input type="text" id="searchInput" aria-label="Search applications" class="search-input" placeholder="Search applications...">
                </div>
                <div style="display: flex; gap: 0.75rem; align-items: center; flex-wrap: wrap;">
                    <div style="display: flex; align-items: center; gap: 0.4rem;">
                        <label for="sortSelect" style="font-size: 0.8rem; color: var(--text-secondary); white-space: nowrap;">Sort by:</label>
                        <select id="sortSelect" onchange="changeSortMode(this.value)" style="background: rgba(15, 23, 42, 0.75); border: 1px solid var(--card-border); color: var(--text-primary); padding: 0.55rem 0.75rem; border-radius: 10px; font-size: 0.82rem; font-family: inherit; cursor: pointer;">
                            <option value="default">Default (CLI First)</option>
                            <option value="method">Install / Update Type</option>
                            <option value="status">Status (Outdated First)</option>
                            <option value="name">Application Name (A–Z)</option>
                        </select>
                    </div>
                    <div class="filter-buttons">
                        <button class="btn active" id="btnAll" onclick="filterApps('all')">All Apps</button>
                        <button class="btn" id="btnOutdated" onclick="filterApps('outdated')">Outdated</button>
                        <button class="btn" id="btnUpToDate" onclick="filterApps('up_to_date')">Up to Date</button>
                        <button class="btn" id="btnUnchecked" onclick="filterApps('unchecked')" style="display: none;">Not Verified</button>
                        <button class="btn" id="btnIgnored" onclick="filterApps('ignored')">Ignored</button>
                        <button class="btn" id="btnFalseAlarm" onclick="filterApps('false_alarm')">False Alarms</button>
                    </div>
                </div>
            </div>

            <div class="table-responsive" tabindex="0" role="region" aria-label="Application updates">
                <table id="appsTable">
                    <colgroup>
                        <col style="width: 23%;">
                        <col style="width: 14%;">
                        <col style="width: 22%;">
                        <col style="width: 14%;">
                        <col style="width: 27%;">
                    </colgroup>
                    <thead>
                        <tr>
                            <th style="cursor: pointer; user-select: none;" onclick="toggleHeaderSort('name')" title="Click to sort by Application Name">Application <span id="sortIcon-name" style="opacity: 0.45;">↕</span></th>
                            <th style="cursor: pointer; user-select: none;" onclick="toggleHeaderSort('status')" title="Click to sort by Update Status">Status <span id="sortIcon-status" style="opacity: 0.45;">↕</span></th>
                            <th>Versions</th>
                            <th style="cursor: pointer; user-select: none;" onclick="toggleHeaderSort('method')" title="Click to group &amp; sort by Install / Update Type">Install Method <span id="sortIcon-method" style="opacity: 0.45;">↕</span></th>
                            <th>Actions</th>
                        </tr>
                    </thead>
                    <tbody id="appsTableBody">
                        <!-- Populated by JS -->
                    </tbody>
                </table>
            </div>
        </div>

        <footer style="margin-top: 3rem; border-top: 1px solid rgba(255, 255, 255, 0.05); padding-top: 1.5rem; display: flex; justify-content: center; text-align: center; color: var(--text-secondary); font-size: 0.8rem; padding-bottom: 2rem;">
            <div style="line-height: 1.8;">
                © 2026 Lieder Digital, LLC. All rights reserved. <br>
                <a href="https://appmechanic.dev?utm_source=app_mechanic_macos&utm_medium=desktop_app&utm_campaign=footer_link" target="_blank" style="color: inherit; text-decoration: underline;">App Mechanic</a> v{{APP_VERSION}} · <a href="#" onclick="openSelfUpdateModal(); return false;" style="color: #93c5fd; text-decoration: underline;">How to Update</a> <span id="app-update-notice" style="display: none; color: var(--accent-red); margin-left: 0.5rem; font-weight: 500;">(Update Available! <a id="app-update-link" href="#" onclick="openSelfUpdateModal(); return false;" style="color: var(--accent-red); text-decoration: underline;">Download &amp; Instructions</a>)</span>
            </div>
        </footer>
    </div>

    <!-- Initial Scan Progress Overlay -->
    <div id="initialScanModal" style="display: none; position: fixed; top: 0; left: 0; width: 100%; height: 100%; background: rgba(11, 15, 25, 0.88); z-index: 1200; align-items: center; justify-content: center; backdrop-filter: blur(8px);">
        <div style="background: rgba(20, 26, 46, 0.95); border: 1px solid rgba(59, 130, 246, 0.45); padding: 2.25rem 2rem; border-radius: 18px; width: 460px; max-width: 92%; text-align: center; box-shadow: 0 24px 60px rgba(0,0,0,0.7);">
            <div style="width: 48px; height: 48px; border: 3px solid rgba(59, 130, 246, 0.25); border-top-color: var(--accent-blue); border-radius: 50%; margin: 0 auto 1.25rem auto; animation: spin 0.85s linear infinite;"></div>
            <h2 style="margin: 0 0 0.6rem 0; color: var(--text-primary); font-size: 1.35rem;">App Mechanic is Scanning Your Mac...</h2>
            <p style="color: var(--text-secondary); font-size: 0.92rem; line-height: 1.55; margin-bottom: 1rem;">
                Hang tight! We're inspecting your installed applications, Mac App Store receipts, Homebrew Casks, and developer tools.
            </p>
            <div style="background: rgba(59, 130, 246, 0.1); border: 1px solid rgba(59, 130, 246, 0.25); border-radius: 10px; padding: 0.7rem 0.9rem; font-size: 0.82rem; color: #93c5fd; line-height: 1.45;">
                ⏱️ Depending on how many apps you have installed, this initial scan usually takes <strong>10–30 seconds</strong>. This page will update automatically as soon as it finishes!
            </div>
        </div>
    </div>

    <!-- App Mechanic Self-Update & Version Guide Modal -->
    <div id="selfUpdateModal" style="display: none; position: fixed; top: 0; left: 0; width: 100%; height: 100%; background: rgba(0,0,0,0.82); z-index: 1000; align-items: center; justify-content: center; backdrop-filter: blur(6px);">
        <div style="background: var(--bg-color); border: 1px solid rgba(59, 130, 246, 0.4); padding: 2rem; border-radius: 16px; width: 520px; max-width: 92%; text-align: left; box-shadow: 0 20px 50px rgba(0,0,0,0.6);">
            <div style="display: flex; align-items: center; justify-content: space-between; margin-bottom: 0.75rem;">
                <div style="display: flex; align-items: center; gap: 0.6rem;">
                    <span style="font-size: 1.4rem;">🔧</span>
                    <h2 style="margin: 0; color: var(--text-primary); font-size: 1.3rem;">About &amp; How to Update App Mechanic</h2>
                </div>
                <span style="background: rgba(59, 130, 246, 0.15); border: 1px solid rgba(59, 130, 246, 0.35); color: #93c5fd; padding: 0.25rem 0.65rem; border-radius: 999px; font-family: monospace; font-size: 0.82rem; font-weight: 600;">v{{APP_VERSION}}</span>
            </div>
            <p id="selfUpdateStatusText" style="color: var(--text-secondary); margin-bottom: 1.1rem; font-size: 0.9rem; line-height: 1.5;">
                You are currently running <strong style="color: var(--text-primary);">App Mechanic v{{APP_VERSION}}</strong>. Follow these simple steps whenever you install a newer version:
            </p>
            <div style="background: rgba(15, 23, 42, 0.85); border: 1px solid var(--card-border); border-radius: 12px; padding: 1.1rem 1.2rem; margin-bottom: 1.25rem; display: flex; flex-direction: column; gap: 0.85rem; font-size: 0.88rem; line-height: 1.5; color: #e2e8f0;">
                <div style="display: flex; gap: 0.75rem; align-items: flex-start;">
                    <span style="background: rgba(59, 130, 246, 0.2); color: #93c5fd; font-weight: 700; min-width: 24px; height: 24px; border-radius: 50%; display: inline-flex; align-items: center; justify-content: center; font-size: 0.78rem; margin-top: 0.1rem;">1</span>
                    <div><strong>Download the latest release ZIP</strong> using the blue button below (e.g. <code>AppMechanic-vX.Y.Z-Signed.zip</code>).</div>
                </div>
                <div style="display: flex; gap: 0.75rem; align-items: flex-start;">
                    <span style="background: rgba(244, 63, 94, 0.2); color: #fda4af; font-weight: 700; min-width: 24px; height: 24px; border-radius: 50%; display: inline-flex; align-items: center; justify-content: center; font-size: 0.78rem; margin-top: 0.1rem;">2</span>
                    <div><strong>Quit App Mechanic first!</strong> Click the red <strong>🛑 Quit</strong> button in the top-right corner of this page (or below) before replacing the app, otherwise macOS won't let you overwrite it while it's running.</div>
                </div>
                <div style="display: flex; gap: 0.75rem; align-items: flex-start;">
                    <span style="background: rgba(59, 130, 246, 0.2); color: #93c5fd; font-weight: 700; min-width: 24px; height: 24px; border-radius: 50%; display: inline-flex; align-items: center; justify-content: center; font-size: 0.78rem; margin-top: 0.1rem;">3</span>
                    <div><strong>Unzip &amp; drag into Applications:</strong> Open your <strong>Downloads</strong> folder (Safari unzips it automatically; if you see a <code>.zip</code> file, double-click it first). Drag the new <strong>App Mechanic.app</strong> into your <strong>Applications</strong> folder.</div>
                </div>
                <div style="display: flex; gap: 0.75rem; align-items: flex-start;">
                    <span style="background: rgba(16, 185, 129, 0.2); color: #6ee7b7; font-weight: 700; min-width: 24px; height: 24px; border-radius: 50%; display: inline-flex; align-items: center; justify-content: center; font-size: 0.78rem; margin-top: 0.1rem;">4</span>
                    <div><strong>Click "Replace":</strong> When macOS asks if you want to Keep Both, Stop, or Replace, click <strong>Replace</strong>, then open <strong>App Mechanic</strong> from Applications!</div>
                </div>
            </div>
            <div style="display: flex; flex-direction: column; gap: 0.6rem;">
                <div style="display: flex; gap: 0.6rem;">
                    <a id="selfUpdateDownloadBtn" href="https://github.com/liederdigital/app-mechanic/releases/latest" target="_blank" class="btn" style="flex: 1.3; text-align: center; text-decoration: none; background: var(--accent-blue); border-color: var(--accent-blue); color: white; font-weight: 600;">⬇️ Download Latest Release (.zip)</a>
                    <button onclick="quitServer()" class="btn" style="flex: 1; background: rgba(244, 63, 94, 0.15); border-color: rgba(244, 63, 94, 0.4); color: #fda4af; font-weight: 600;">🛑 Quit App Mechanic Now</button>
                </div>
                <div style="display: flex; gap: 0.6rem;">
                    <button onclick="document.getElementById('selfUpdateModal').style.display='none'" class="btn" style="flex: 1; background: rgba(255,255,255,0.08); color: white;">Close</button>
                </div>
            </div>
        </div>
    </div>

    <!-- Active Browser Update Guide Modal -->
    <div id="browserUpdateModal" onclick="if (event.target === this) this.style.display='none'" style="display: none; position: fixed; top: 0; left: 0; width: 100%; height: 100%; background: rgba(0,0,0,0.82); z-index: 1000; align-items: center; justify-content: center; backdrop-filter: blur(6px);">
        <div style="background: var(--bg-color); border: 1px solid rgba(59, 130, 246, 0.4); padding: 2rem; border-radius: 16px; width: 520px; max-width: 92%; text-align: left; box-shadow: 0 20px 50px rgba(0,0,0,0.6);">
            <div style="display: flex; align-items: center; justify-content: space-between; gap: 0.75rem; margin-bottom: 0.75rem;">
                <div style="display: flex; align-items: center; gap: 0.6rem; min-width: 0;">
                    <span style="font-size: 1.4rem;">🌐</span>
                    <h2 id="browserModalTitle" style="margin: 0; color: var(--text-primary); font-size: 1.28rem;">How to Update Your Browser</h2>
                </div>
                <span id="browserModalVersionPill" style="display: none; background: rgba(244, 63, 94, 0.16); border: 1px solid rgba(244, 63, 94, 0.35); color: #fda4af; padding: 0.25rem 0.65rem; border-radius: 999px; font-family: monospace; font-size: 0.78rem; font-weight: 600; white-space: nowrap;"></span>
            </div>
            <p id="browserModalIntro" style="color: var(--text-secondary); margin-bottom: 1rem; font-size: 0.9rem; line-height: 1.5;"></p>

            <div id="browserModalUrlBox" style="display: none; background: rgba(15, 23, 42, 0.9); border: 1px solid rgba(59, 130, 246, 0.35); border-radius: 12px; padding: 0.85rem 1rem; margin-bottom: 1rem; align-items: center; justify-content: space-between; gap: 0.75rem;">
                <code id="browserModalUrlText" style="color: #93c5fd; font-size: 0.92rem; font-weight: 600; overflow-wrap: anywhere;"></code>
                <button id="browserModalCopyBtn" onclick="copyBrowserUpdateUrl(this)" class="btn" style="background: #245bc4; border-color: var(--accent-blue); color: white; font-weight: 600; padding: 0.45rem 0.9rem; white-space: nowrap;">📋 Copy URL</button>
            </div>

            <div id="browserModalSteps" style="background: rgba(15, 23, 42, 0.85); border: 1px solid var(--card-border); border-radius: 12px; padding: 1.05rem 1.15rem; margin-bottom: 1.15rem; display: flex; flex-direction: column; gap: 0.8rem; font-size: 0.88rem; line-height: 1.5; color: #e2e8f0;"></div>

            <div style="display: flex; flex-direction: column; gap: 0.6rem;">
                <button id="browserModalSafariBtn" onclick="openMacSoftwareUpdate(this)" class="btn" style="display: none; background: #245bc4; border-color: var(--accent-blue); color: white; font-weight: 600;">⚙️ Open macOS Software Update</button>
                <button onclick="document.getElementById('browserUpdateModal').style.display='none'" class="btn" style="background: rgba(255,255,255,0.08); color: white;">Close</button>
            </div>
        </div>
    </div>

    <!-- Unlock Modal -->
    <div id="unlockModal" style="display: none; position: fixed; top: 0; left: 0; width: 100%; height: 100%; background: rgba(0,0,0,0.8); z-index: 1000; align-items: center; justify-content: center;">
        <div style="background: var(--bg-color); border: 1px solid var(--card-border); padding: 2rem; border-radius: 12px; width: 400px; max-width: 90%; text-align: center;">
            <h2 style="margin-top: 0; color: var(--text-primary);">Unlock Pro Features</h2>
            <p style="color: var(--text-secondary); margin-bottom: 1.5rem; font-size: 0.9rem;">
                App Mechanic is free to scan your macOS apps. Upgrade to Pro to unlock AI &amp; CLI tool scanning (Claude Code, Grok, Meta Muse, Vibe, OpenClaw, Homebrew, NPM, uv), one-click app launching, and release ignoring.
            </p>
            <input type="text" id="licenseKeyInput" aria-label="Gumroad license key" placeholder="Enter Gumroad License Key" style="width: 100%; padding: 0.8rem; border-radius: 6px; border: 1px solid var(--card-border); background: var(--card-bg); color: white; margin-bottom: 1rem; box-sizing: border-box;">
            <div style="display: flex; gap: 1rem; justify-content: center;">
                <button onclick="document.getElementById('unlockModal').style.display='none'" class="btn" style="flex: 1;">Cancel</button>
                <button onclick="activateLicense()" id="btnActivate" class="btn" style="flex: 1; background: var(--accent-blue); color: white; border-color: var(--accent-blue);">Activate</button>
            </div>
            <div style="margin-top: 1rem;">
                <a href="https://store.liederdigital.com/l/appmechanic" target="_blank" style="color: var(--accent-blue); text-decoration: none; font-size: 0.85rem;">Purchase a Pro License →</a>
            </div>
        </div>
    </div>

    <!-- False Alarm & Inaccuracy Report Modal -->
    <div id="falseAlarmModal" style="display: none; position: fixed; top: 0; left: 0; width: 100%; height: 100%; background: rgba(0,0,0,0.82); z-index: 1000; align-items: center; justify-content: center; backdrop-filter: blur(6px);">
        <div style="background: var(--bg-color); border: 1px solid rgba(168, 85, 247, 0.35); padding: 2rem; border-radius: 16px; width: 480px; max-width: 92%; text-align: left; box-shadow: 0 20px 50px rgba(0,0,0,0.6);">
            <div style="display: flex; align-items: center; gap: 0.6rem; margin-bottom: 0.5rem;">
                <span style="font-size: 1.4rem;">🚩</span>
                <h2 style="margin: 0; color: var(--text-primary); font-size: 1.3rem;">Marked as False Alarm</h2>
            </div>
            <p style="color: var(--text-secondary); margin-bottom: 1rem; font-size: 0.88rem; line-height: 1.5;">
                <strong id="faModalAppName" style="color: var(--text-primary);">App</strong> is now flagged locally as a <strong>False Alarm</strong> and counted as healthy in your system score (even if the upstream catalog bumps versions again). Want to send these mismatch details so we can refine the scanner?
            </p>
            <pre id="faDiagnosticBox" style="background: rgba(15, 23, 42, 0.85); border: 1px solid var(--card-border); border-radius: 10px; padding: 0.85rem 1rem; color: #cbd5e1; font-family: monospace; font-size: 0.78rem; line-height: 1.55; overflow-x: auto; margin-bottom: 1.25rem; white-space: pre-wrap;"></pre>
            <div style="display: flex; flex-direction: column; gap: 0.6rem;">
                <div style="display: flex; gap: 0.6rem;">
                    <a id="faGithubBtn" href="#" target="_blank" class="btn" style="flex: 1; text-align: center; text-decoration: none; background: rgba(168, 85, 247, 0.18); border-color: rgba(168, 85, 247, 0.45); color: #e9d5ff; font-weight: 600;">🐙 Report on GitHub</a>
                    <a id="faEmailBtn" href="#" class="btn" style="flex: 1; text-align: center; text-decoration: none; background: rgba(59, 130, 246, 0.18); border-color: rgba(59, 130, 246, 0.45); color: #bfdbfe; font-weight: 600;">✉️ Report via Email</a>
                </div>
                <div style="display: flex; gap: 0.6rem;">
                    <button onclick="copyFalseAlarmDiag(this)" class="btn" style="flex: 1;">📋 Copy Diagnostics</button>
                    <button onclick="document.getElementById('falseAlarmModal').style.display='none'" class="btn" style="flex: 1; background: rgba(255,255,255,0.08); color: white;">Done</button>
                </div>
            </div>
        </div>
    </div>

    <!-- Update Error / Issue Report Modal -->
    <div id="updateErrorModal" style="display: none; position: fixed; top: 0; left: 0; width: 100%; height: 100%; background: rgba(0,0,0,0.82); z-index: 1000; align-items: center; justify-content: center; backdrop-filter: blur(6px);">
        <div style="background: var(--bg-color); border: 1px solid rgba(244, 63, 94, 0.4); padding: 2rem; border-radius: 16px; width: 520px; max-width: 92%; text-align: left; box-shadow: 0 20px 50px rgba(0,0,0,0.6);">
            <div style="display: flex; align-items: center; gap: 0.6rem; margin-bottom: 0.5rem;">
                <span style="font-size: 1.4rem;">⚠️</span>
                <h2 style="margin: 0; color: var(--text-primary); font-size: 1.3rem;">Report Update / App Error</h2>
            </div>
            <p style="color: var(--text-secondary); margin-bottom: 0.9rem; font-size: 0.88rem; line-height: 1.5;">
                Log or report an update error for <strong id="ueModalAppName" style="color: var(--text-primary);">App</strong>. Paste any terminal output or error details below:
            </p>
            <textarea id="ueErrorNotes" rows="4" placeholder="Paste terminal error output or describe what went wrong (e.g. env: node: No such file or directory)..." oninput="refreshUpdateErrorLinks()" style="width: 100%; background: rgba(15, 23, 42, 0.9); border: 1px solid var(--card-border); border-radius: 10px; padding: 0.75rem; color: var(--text-primary); font-family: monospace; font-size: 0.78rem; line-height: 1.45; margin-bottom: 0.85rem; resize: vertical;"></textarea>
            <pre id="ueDiagnosticBox" style="background: rgba(15, 23, 42, 0.85); border: 1px solid var(--card-border); border-radius: 10px; padding: 0.85rem 1rem; color: #cbd5e1; font-family: monospace; font-size: 0.76rem; line-height: 1.5; overflow-x: auto; max-height: 170px; overflow-y: auto; margin-bottom: 1.15rem; white-space: pre-wrap;"></pre>
            <div style="display: flex; flex-direction: column; gap: 0.6rem;">
                <div style="display: flex; gap: 0.6rem;">
                    <button id="ueLogLocalBtn" onclick="saveUpdateErrorLocal(this)" class="btn" style="flex: 1; background: rgba(244, 63, 94, 0.18); border-color: rgba(244, 63, 94, 0.45); color: #fecdd3; font-weight: 600;">📝 Log Error Locally</button>
                    <button onclick="copyUpdateErrorDiag(this)" class="btn" style="flex: 1;">📋 Copy Error Report</button>
                </div>
                <div style="display: flex; gap: 0.6rem;">
                    <a id="ueGithubBtn" href="#" target="_blank" class="btn" style="flex: 1; text-align: center; text-decoration: none; background: rgba(168, 85, 247, 0.18); border-color: rgba(168, 85, 247, 0.45); color: #e9d5ff; font-weight: 600;">🐙 Report on GitHub</a>
                    <a id="ueEmailBtn" href="#" class="btn" style="flex: 1; text-align: center; text-decoration: none; background: rgba(59, 130, 246, 0.18); border-color: rgba(59, 130, 246, 0.45); color: #bfdbfe; font-weight: 600;">✉️ Report via Email</a>
                </div>
                <div style="display: flex; gap: 0.6rem;">
                    <button onclick="document.getElementById('updateErrorModal').style.display='none'" class="btn" style="flex: 1; background: rgba(255,255,255,0.08); color: white;">Close</button>
                </div>
            </div>
        </div>
    </div>

    <script>
        const isProUnlocked = {{IS_PRO_UNLOCKED}};
        let currentFilter = 'all';
        let currentSort = 'default';
        let sortAsc = true;
        let scanData = [];
        let lastScanTimeStr = '';
        let scanHistory = {{HISTORY_JSON}};

        const METHOD_SORT_ORDER = {
            'Homebrew': 1,
            'Homebrew CLI': 2,
            'Mac App Store': 3,
            'AI CLI': 4,
            'NPM': 5,
            'uv': 6,
            'Pipx': 7,
            'Manual / OS': 8
        };

        const STATUS_SORT_ORDER = {
            'outdated': 1,
            'ignored': 2,
            'unchecked': 3,
            'false_alarm': 4,
            'up_to_date': 5
        };

        const BROWSER_PROFILES = {
            chrome: {
                id: 'chrome',
                name: 'Google Chrome',
                bundleIds: ['com.google.chrome', 'com.google.chrome.beta', 'com.google.chrome.dev', 'com.google.chrome.canary'],
                names: ['google chrome', 'google chrome beta', 'google chrome dev', 'google chrome canary'],
                updateUrl: 'chrome://settings/help',
                menuPath: 'Chrome → About Google Chrome'
            },
            brave: {
                id: 'brave',
                name: 'Brave Browser',
                bundleIds: ['com.brave.browser', 'com.brave.browser.beta', 'com.brave.browser.nightly'],
                names: ['brave browser', 'brave browser beta', 'brave browser nightly'],
                updateUrl: 'brave://settings/help',
                menuPath: 'Brave → About Brave'
            },
            edge: {
                id: 'edge',
                name: 'Microsoft Edge',
                bundleIds: ['com.microsoft.edgemac', 'com.microsoft.edgemac.beta', 'com.microsoft.edgemac.dev', 'com.microsoft.edgemac.canary'],
                names: ['microsoft edge', 'microsoft edge beta', 'microsoft edge dev', 'microsoft edge canary'],
                updateUrl: 'edge://settings/help',
                menuPath: 'Microsoft Edge → About Microsoft Edge'
            },
            vivaldi: {
                id: 'vivaldi',
                name: 'Vivaldi',
                bundleIds: ['com.vivaldi.vivaldi'],
                names: ['vivaldi'],
                updateUrl: 'vivaldi://about',
                menuPath: 'Vivaldi → Check for Updates…'
            },
            opera: {
                id: 'opera',
                name: 'Opera',
                bundleIds: ['com.operasoftware.opera', 'com.operasoftware.operagx'],
                names: ['opera', 'opera gx'],
                updateUrl: 'opera://update',
                menuPath: 'Opera → Update & Recovery…'
            },
            arc: {
                id: 'arc',
                name: 'Arc',
                bundleIds: ['company.thebrowser.browser'],
                names: ['arc'],
                updateUrl: null,
                menuPath: 'Arc → Check for Updates…'
            },
            dia: {
                id: 'dia',
                name: 'Dia',
                bundleIds: ['company.thebrowser.dia'],
                names: ['dia'],
                updateUrl: null,
                menuPath: 'Dia → Check for Updates…'
            },
            firefox: {
                id: 'firefox',
                name: 'Firefox',
                bundleIds: ['org.mozilla.firefox', 'org.mozilla.firefoxdeveloperedition', 'org.mozilla.nightly'],
                names: ['firefox', 'firefox developer edition', 'firefox nightly'],
                updateUrl: null,
                menuPath: 'Firefox → About Firefox'
            },
            zen: {
                id: 'zen',
                name: 'Zen Browser',
                bundleIds: ['app.zen-browser.zen', 'io.github.zen_browser.zen'],
                names: ['zen', 'zen browser'],
                updateUrl: null,
                menuPath: 'Zen → About Zen'
            },
            safari: {
                id: 'safari',
                name: 'Safari',
                bundleIds: ['com.apple.safari'],
                names: ['safari'],
                updateUrl: null,
                isSafari: true,
                menuPath: 'System Settings → General → Software Update'
            }
        };

        function detectActiveBrowserSync() {
            const ua = navigator.userAgent || '';
            const brands = (navigator.userAgentData && Array.isArray(navigator.userAgentData.brands))
                ? navigator.userAgentData.brands.map(b => (b.brand || '').toLowerCase())
                : [];
            const hasBrand = (needle) => brands.some(b => b.includes(needle));

            try {
                const arcPalette = getComputedStyle(document.documentElement).getPropertyValue('--arc-palette-title');
                if (arcPalette && arcPalette.trim()) return BROWSER_PROFILES.arc;
            } catch (e) {}

            if (ua.includes('Edg/') || hasBrand('microsoft edge')) return BROWSER_PROFILES.edge;
            if (ua.includes('OPR/') || hasBrand('opera')) return BROWSER_PROFILES.opera;
            if (ua.includes('Vivaldi/') || hasBrand('vivaldi')) return BROWSER_PROFILES.vivaldi;
            if (hasBrand('brave')) return BROWSER_PROFILES.brave;
            if (ua.includes('Zen/')) return BROWSER_PROFILES.zen;
            if (ua.includes('Firefox/')) return BROWSER_PROFILES.firefox;
            if (ua.includes('Dia/')) return BROWSER_PROFILES.dia;
            if (hasBrand('google chrome') || (ua.includes('Chrome/') && !ua.includes('Chromium/'))) return BROWSER_PROFILES.chrome;
            if (ua.includes('Safari/') && !ua.includes('Chrome/') && !ua.includes('Chromium/')) return BROWSER_PROFILES.safari;
            return null;
        }

        let activeBrowserProfile = detectActiveBrowserSync();
        if (navigator.brave && typeof navigator.brave.isBrave === 'function') {
            navigator.brave.isBrave().then(isBrave => {
                if (isBrave && (!activeBrowserProfile || activeBrowserProfile.id !== 'brave')) {
                    activeBrowserProfile = BROWSER_PROFILES.brave;
                    if (scanData && scanData.length > 0) updateUI(scanData, lastScanTimeStr);
                }
            }).catch(() => {});
        }

        function matchActiveBrowser(row) {
            if (!activeBrowserProfile || !row || row.type === 'cli') return null;
            const bid = (row.bundle_id || '').toLowerCase();
            const rname = (row.name || '').toLowerCase();
            const lname = (row.launch_name || '').toLowerCase();
            if (bid && activeBrowserProfile.bundleIds.includes(bid)) return activeBrowserProfile;
            if (activeBrowserProfile.names.includes(rname) || activeBrowserProfile.names.includes(lname)) return activeBrowserProfile;
            return null;
        }

        function escapeHtmlAttr(str) {
            return String(str || '')
                .replace(/&/g, '&amp;')
                .replace(/"/g, '&quot;')
                .replace(/</g, '&lt;')
                .replace(/>/g, '&gt;');
        }

        function changeSortMode(mode) {
            currentSort = mode;
            sortAsc = true;
            updateSortIcons();
            updateUI(scanData, lastScanTimeStr);
        }

        function toggleHeaderSort(column) {
            if (currentSort === column) {
                sortAsc = !sortAsc;
            } else {
                currentSort = column;
                sortAsc = true;
            }
            const sel = document.getElementById('sortSelect');
            if (sel) sel.value = column;
            updateSortIcons();
            updateUI(scanData, lastScanTimeStr);
        }

        function updateSortIcons() {
            ['name', 'status', 'method'].forEach(col => {
                const el = document.getElementById('sortIcon-' + col);
                if (!el) return;
                if (currentSort === col) {
                    el.textContent = sortAsc ? '↑' : '↓';
                    el.style.opacity = '1';
                    el.style.color = 'var(--accent-blue)';
                } else {
                    el.textContent = '↕';
                    el.style.opacity = '0.45';
                    el.style.color = '';
                }
            });
        }

        function updateHistoryUI(historyData) {
            const container = document.getElementById('historyList');
            container.innerHTML = '';
            if (!historyData || historyData.length === 0) {
                container.innerHTML = '<div style="padding: 1rem; text-align: center; color: var(--text-secondary);">No history available yet. Run a scan to build history.</div>';
                return;
            }
            
            // Show latest first
            [...historyData].reverse().forEach(entry => {
                const item = document.createElement('div');
                item.className = 'history-item';
                item.innerHTML = `
                    <span>${entry.timestamp}</span>
                    <span>
                        <span class="history-pct">${entry.percentage}%</span> up to date 
                        (<span class="history-up">${entry.up_to_date_count}</span> updated, 
                        <span style="color: var(--accent-red);">${entry.outdated_count}</span> pending)
                    </span>
                `;
                container.appendChild(item);
            });
        }

        function updateUI(data, scanTime, historyData) {
            scanData = data;
            if (scanTime) {
                lastScanTimeStr = scanTime;
                document.getElementById('lblScanTime').textContent = scanTime;
            }
            if (historyData) {
                scanHistory = historyData;
            }
            updateHistoryUI(scanHistory);

            const total = data.length;
            const outdated = data.filter(x => x.status === 'outdated').length;
            const ignored = data.filter(x => x.status === 'ignored').length;
            const unchecked = data.filter(x => x.status === 'unchecked').length;
            const falseAlarms = data.filter(x => x.status === 'false_alarm').length;
            const upToDate = data.filter(x => x.status === 'up_to_date' || x.status === 'false_alarm').length;
            const healthy = upToDate + ignored;
            const verifiedTotal = healthy + outdated;
            const pct = verifiedTotal > 0 ? Math.round((healthy / verifiedTotal) * 1000) / 10 : 0;

            // Update stats labels
            document.getElementById('lblOverallPct').textContent = pct + '%';
            document.getElementById('lblProgressRingText').textContent = Math.round(pct) + '%';
            document.getElementById('lblUpToDateCount').textContent = upToDate;
            document.getElementById('lblOutdatedCount').textContent = outdated;
            const lblIgnored = document.getElementById('lblIgnoredCount');
            if (lblIgnored) lblIgnored.textContent = ignored;

            // Update filter button labels
            document.getElementById('btnAll').textContent = `All Apps (${total})`;
            document.getElementById('btnOutdated').textContent = `Outdated (${outdated})`;
            document.getElementById('btnUpToDate').textContent = `Up to Date (${upToDate})`;
            const btnUnchecked = document.getElementById('btnUnchecked');
            if (btnUnchecked) {
                btnUnchecked.textContent = `Not Verified (${unchecked})`;
                btnUnchecked.style.display = unchecked > 0 ? '' : 'none';
                if (unchecked === 0 && currentFilter === 'unchecked') {
                    filterApps('all');
                    return;
                }
            }
            const btnIgnored = document.getElementById('btnIgnored');
            if (btnIgnored) btnIgnored.textContent = `Ignored (${ignored})`;
            const btnFalseAlarm = document.getElementById('btnFalseAlarm');
            if (btnFalseAlarm) btnFalseAlarm.textContent = `False Alarms (${falseAlarms})`;

            // Update progress ring stroke dashoffset
            const circle = document.getElementById('progressRingCircle');
            const offset = 226 - (226 * pct / 100);
            circle.style.strokeDashoffset = offset;

            // Render table
            const tbody = document.getElementById('appsTableBody');
            tbody.innerHTML = '';
            const dir = sortAsc ? 1 : -1;
            const sortedData = [...data].sort((a, b) => {
                if (currentSort === 'method') {
                    const mA = METHOD_SORT_ORDER[a.install_method] || 99;
                    const mB = METHOD_SORT_ORDER[b.install_method] || 99;
                    if (mA !== mB) return (mA - mB) * dir;
                    const sA = STATUS_SORT_ORDER[a.status] || 99;
                    const sB = STATUS_SORT_ORDER[b.status] || 99;
                    if (sA !== sB) return sA - sB;
                    return a.name.localeCompare(b.name);
                } else if (currentSort === 'status') {
                    const sA = STATUS_SORT_ORDER[a.status] || 99;
                    const sB = STATUS_SORT_ORDER[b.status] || 99;
                    if (sA !== sB) return (sA - sB) * dir;
                    return a.name.localeCompare(b.name);
                } else if (currentSort === 'name') {
                    return a.name.localeCompare(b.name) * dir;
                } else {
                    const aIsCLI = a.type === 'cli';
                    const bIsCLI = b.type === 'cli';
                    if (aIsCLI && !bIsCLI) return -1;
                    if (!aIsCLI && bIsCLI) return 1;
                    return a.name.localeCompare(b.name);
                }
            });
            
            sortedData.forEach(row => {
                let statusLabel = 'Update Available';
                let statusEmoji = '🔴';
                
                if (row.status === 'unchecked') {
                    statusLabel = 'Not verified';
                    statusEmoji = '⚪';
                } else if (row.status === 'up_to_date') {
                    statusLabel = 'Up to Date';
                    statusEmoji = '🟢';
                } else if (row.status === 'ignored') {
                    statusLabel = 'Ignored';
                    statusEmoji = '🟡';
                } else if (row.status === 'false_alarm') {
                    statusLabel = 'Up to Date · False Alarm';
                    statusEmoji = '🟢';
                }
                
                const escName = row.name.replace(/'/g, "\\'");
                const escLaunch = (row.launch_name || row.name).replace(/'/g, "\\'");
                const escInst = (row.installed || '').replace(/'/g, "\\'");
                const escLate = (row.latest || '').replace(/'/g, "\\'");
                const escSrc = (row.source || '').replace(/'/g, "\\'");
                const escMeth = (row.install_method || '').replace(/'/g, "\\'");
                const escCmd = (row.update_cmd || '').replace(/'/g, "\\'");

                let actionsHtml = `<div class="action-cell" style="justify-content: space-between; width: 100%;">`;
                actionsHtml += `<div style="display: flex; gap: 0.35rem; align-items: center; flex-wrap: wrap; min-width: 0; flex: 1;">`;
                const isSelfRow = (row.name || '').toLowerCase() === 'app mechanic';
                const matchedBrowser = matchActiveBrowser(row);
                if (isSelfRow) {
                    actionsHtml += `<button class="action-btn" style="border-color: rgba(59, 130, 246, 0.45); color: #93c5fd;" onclick="openSelfUpdateModal()">ℹ️ How to Update</button>`;
                } else if (matchedBrowser) {
                    actionsHtml += `<button class="action-btn" style="border-color: rgba(59, 130, 246, 0.45); color: #93c5fd;" title="App Mechanic is open in this browser — view update steps" onclick="openBrowserUpdateModal('${matchedBrowser.id}', '${escName}', '${escInst}', '${escLate}', '${row.status}')">🔄 How to Update</button>`;
                }
                if (isProUnlocked) {
                    if (row.type !== 'cli' && !isSelfRow && !matchedBrowser) {
                        let masIdArg = (row.status === 'outdated' && row.mas_id) ? `'${row.mas_id}'` : `null`;
                        actionsHtml += `<button class="action-btn" onclick="launchApp('${escLaunch}', ${masIdArg})">🚀 Launch</button>`;
                    } else if (row.type === 'cli' && row.status === 'outdated' && !isSelfRow) {
                        let cmdArg = row.update_cmd ? `'${escCmd}'` : `''`;
                        actionsHtml += `<button class="action-btn" style="border-color: var(--accent-blue); color: var(--accent-blue);" onclick="updateCliApp('${escName}', '${escMeth}', ${cmdArg})">⬆️ Update</button>`;
                    }
                    if (row.status === 'outdated') {
                        actionsHtml += `<button class="action-btn" onclick="ignoreRelease('${escName}', '${escLate}')">🚫 Ignore</button>`;
                        actionsHtml += `<button class="action-btn" style="border-color: rgba(168, 85, 247, 0.4); color: #c084fc;" title="Flag this update alert as inaccurate / false positive" onclick="flagFalseAlarm('${escName}', '${escInst}', '${escLate}', '${escSrc}', '${escMeth}')">🚩 False Alarm</button>`;
                    } else if (row.status === 'ignored') {
                        actionsHtml += `<button class="action-btn" onclick="unignoreRelease('${escName}')">↩️ Unignore</button>`;
                    } else if (row.status === 'false_alarm') {
                        actionsHtml += `<button class="action-btn" style="border-color: rgba(168, 85, 247, 0.4); color: #c084fc;" onclick="openFalseAlarmReportModal('${escName}', '${escInst}', '${escLate}', '${escSrc}', '${escMeth}')">📣 Report</button>`;
                        actionsHtml += `<button class="action-btn" onclick="unflagFalseAlarm('${escName}')">↩️ Unflag</button>`;
                    }
                } else {
                    actionsHtml += `<button class="action-btn" onclick="document.getElementById('unlockModal').style.display='flex'">🔒 Unlock Pro</button>`;
                }
                actionsHtml += `</div>`;
                actionsHtml += `<div class="custom-tooltip-wrapper" style="flex-shrink: 0;">
                    <button class="action-btn" style="padding: 0.3rem 0.45rem; border-color: rgba(244, 63, 94, 0.35); color: #fda4af; background: rgba(244, 63, 94, 0.08);" onclick="openUpdateErrorModal('${escName}', '${escInst}', '${escLate}', '${escSrc}', '${escMeth}', '${escCmd}')">⚠️</button>
                    <span class="tooltip-popup tooltip-right">Report / Log Update Error</span>
                </div>`;
                actionsHtml += `</div>`;
                
                let appNameHtml = row.name;
                if (row.homepage) {
                    appNameHtml = `<a href="${row.homepage}" target="_blank" style="color: inherit; text-decoration: none; border-bottom: 1px dotted rgba(255,255,255,0.4);">${row.name}</a>`;
                }
                if (matchedBrowser) {
                    appNameHtml += `<span class="active-browser-tag" title="App Mechanic is currently running in this browser">This Browser</span>`;
                }

                const versionTitle = escapeHtmlAttr(`${row.installed || ''} → ${row.latest || ''}`);
                const latestClassStyle = row.status === 'outdated' ? 'color: var(--accent-red); font-weight: bold;' : '';
                const versionsHtml = `<div class="version-cell" title="${versionTitle}">
                    <span class="version-token">${row.installed}</span>
                    <span class="version-latest-wrap"><span style="opacity: 0.5; flex-shrink: 0;">➔</span><span class="version-token" style="${latestClassStyle}">${row.latest}</span></span>
                </div>`;

                let installBg = 'rgba(16, 185, 129, 0.1)';
                let installColor = 'var(--accent-green)';
                let installBorder = 'rgba(16, 185, 129, 0.2)';

                if (row.install_method === 'Mac App Store') {
                    installBg = 'rgba(59, 130, 246, 0.1)';
                    installColor = 'var(--accent-blue)';
                    installBorder = 'rgba(59, 130, 246, 0.2)';
                } else if (row.install_method === 'Manual / OS') {
                    installBg = 'rgba(148, 163, 184, 0.1)';
                    installColor = 'var(--text-secondary)';
                    installBorder = 'rgba(148, 163, 184, 0.2)';
                } else if (row.install_method === 'Homebrew' || row.install_method === 'Homebrew CLI') {
                    installBg = 'rgba(245, 158, 11, 0.1)';
                    installColor = '#f59e0b';
                    installBorder = 'rgba(245, 158, 11, 0.2)';
                } else if (row.install_method === 'NPM') {
                    installBg = 'rgba(244, 63, 94, 0.1)';
                    installColor = 'var(--accent-red)';
                    installBorder = 'rgba(244, 63, 94, 0.2)';
                } else if (row.install_method === 'Pipx' || row.install_method === 'uv') {
                    installBg = 'rgba(234, 179, 8, 0.1)';
                    installColor = '#eab308';
                    installBorder = 'rgba(234, 179, 8, 0.2)';
                } else if (row.install_method === 'AI CLI') {
                    installBg = 'rgba(139, 92, 246, 0.15)';
                    installColor = '#c4b5fd';
                    installBorder = 'rgba(139, 92, 246, 0.35)';
                }

                const tr = document.createElement('tr');
                tr.className = 'app-row';
                tr.setAttribute('data-status', row.status);
                tr.innerHTML = `
                    <td>
                        <div class="app-name-cell">
                            <span style="flex-shrink: 0;">${statusEmoji}</span>
                            <span class="app-name-text">${appNameHtml}</span>
                        </div>
                    </td>
                    <td>
                        <span class="status-badge status-${row.status}">
                            ${statusLabel}
                        </span>
                    </td>
                    <td>${versionsHtml}</td>
                    <td>
                        <div class="custom-tooltip-wrapper" style="max-width: 100%; min-width: 0;">
                            <span class="source-tag" style="background: ${installBg}; color: ${installColor}; border: 1px solid ${installBorder}; flex: 0 1 104px; min-width: 0; max-width: 100%; overflow: hidden; text-overflow: ellipsis; text-align: center; display: inline-block; box-sizing: border-box;">${row.install_method}</span>
                            <span class="tooltip-icon" style="flex-shrink: 0;" onclick="alert('Update Source: ' + '${escSrc}')">?</span>
                            <span class="tooltip-popup">${row.source}</span>
                        </div>
                    </td>
                    <td>${actionsHtml}</td>
                `;
                tbody.appendChild(tr);
            });

            filterRows();
        }

        function activateLicense() {
            const key = document.getElementById('licenseKeyInput').value.trim();
            if (!key) return;
            const btn = document.getElementById('btnActivate');
            btn.textContent = 'Activating...';
            btn.disabled = true;
            fetch('/api/activate?key=' + encodeURIComponent(key))
                .then(res => res.json())
                .then(res => {
                    if (res.status === 'success') {
                        alert('App Mechanic Pro unlocked successfully! Enjoy.');
                        window.location.reload();
                    } else {
                        alert('Activation failed: ' + res.message);
                        btn.textContent = 'Activate';
                        btn.disabled = false;
                    }
                })
                .catch(err => {
                    alert('Error communicating with server.');
                    btn.textContent = 'Activate';
                    btn.disabled = false;
                });
        }

        function ignoreRelease(appName, version) {
            if (!confirm(`Are you sure you want to ignore the ${version} release for ${appName}?`)) return;
            
            fetch(`/api/ignore?app=${encodeURIComponent(appName)}&version=${encodeURIComponent(version)}`)
                .then(res => res.json())
                .then(res => {
                    if (res.status === 'success') {
                        triggerRefresh();
                    } else {
                        alert('Failed to ignore: ' + res.message);
                    }
                })
                .catch(err => {
                    console.error('Failed to ignore:', err);
                });
        }

        function unignoreRelease(appName) {
            fetch(`/api/unignore?app=${encodeURIComponent(appName)}`)
                .then(res => res.json())
                .then(res => {
                    if (res.status === 'success') {
                        triggerRefresh();
                    } else {
                        alert('Failed to unignore: ' + res.message);
                    }
                })
                .catch(err => {
                    console.error('Failed to unignore:', err);
                });
        }

        function openFalseAlarmReportModal(appName, installedVer, latestVer, source, method) {
            document.getElementById('faModalAppName').textContent = appName;
            const diagLines = [
                `App / Tool:       ${appName}`,
                `Installed:        ${installedVer}`,
                `Reported Latest:  ${latestVer}`,
                `Catalog Source:   ${source}`,
                `Install Method:   ${method}`,
                `macOS Version:    {{MAC_OS}}`,
                `App Mechanic:     v{{APP_VERSION}}`
            ];
            const diagText = diagLines.join('\\n');
            document.getElementById('faDiagnosticBox').textContent = diagText;

            const ghTitle = `[False Alarm] ${appName}: Installed ${installedVer} flagged as ${latestVer} (${source})`;
            const ghLines = [
                '### False Alarm / Catalog Mismatch Report',
                '',
                '| Field | Value |',
                '| :--- | :--- |',
                `| **Application / Tool** | ${appName} |`,
                `| **Installed Version** | ${installedVer} |`,
                `| **Reported Latest Version** | ${latestVer} |`,
                `| **Catalog Source** | ${source} |`,
                `| **Install Method** | ${method} |`,
                '| **macOS Version** | {{MAC_OS}} |',
                '| **App Mechanic Version** | v{{APP_VERSION}} |',
                '',
                '**Additional Context (optional):**',
                `The app reports itself as up to date at version ${installedVer}.`
            ];
            const ghBody = ghLines.join('\\n');
            document.getElementById('faGithubBtn').href = `https://github.com/liederdigital/app-mechanic/issues/new?title=${encodeURIComponent(ghTitle)}&body=${encodeURIComponent(ghBody)}`;

            const emailSubject = `App Mechanic False Alarm: ${appName} (${installedVer} -> ${latestVer})`;
            const emailBody = ['Hi Lieder Digital team,', '', `App Mechanic flagged an inaccurate update for ${appName}:`, '', diagText, '', 'Notes:'].join('\\n');
            document.getElementById('faEmailBtn').href = `mailto:appsupport@liederdigital.com?subject=${encodeURIComponent(emailSubject)}&body=${encodeURIComponent(emailBody)}`;

            document.getElementById('falseAlarmModal').style.display = 'flex';
        }

        function copyFalseAlarmDiag(btn) {
            const text = document.getElementById('faDiagnosticBox').textContent;
            navigator.clipboard.writeText(text).then(() => {
                const orig = btn.textContent;
                btn.textContent = '✓ Copied!';
                setTimeout(() => { btn.textContent = orig; }, 1600);
            });
        }

        function flagFalseAlarm(appName, installedVer, latestVer, source, method) {
            const url = `/api/false_alarm?app=${encodeURIComponent(appName)}&installed=${encodeURIComponent(installedVer)}&latest=${encodeURIComponent(latestVer)}&source=${encodeURIComponent(source)}&method=${encodeURIComponent(method)}`;
            fetch(url)
                .then(res => res.json())
                .then(res => {
                    if (res.status === 'success') {
                        openFalseAlarmReportModal(appName, installedVer, latestVer, source, method);
                        triggerRefresh();
                    } else {
                        alert('Failed to flag false alarm: ' + res.message);
                    }
                })
                .catch(err => {
                    console.error('Failed to flag false alarm:', err);
                });
        }

        let currentUpdateErrorCtx = {};

        function openUpdateErrorModal(appName, installedVer, latestVer, source, method, updateCmd) {
            currentUpdateErrorCtx = { appName, installedVer, latestVer, source, method, updateCmd: updateCmd || '' };
            document.getElementById('ueModalAppName').textContent = appName;
            document.getElementById('ueErrorNotes').value = '';
            const logBtn = document.getElementById('ueLogLocalBtn');
            if (logBtn) logBtn.textContent = '📝 Log Error Locally';
            refreshUpdateErrorLinks();
            document.getElementById('updateErrorModal').style.display = 'flex';
        }

        function refreshUpdateErrorLinks() {
            const c = currentUpdateErrorCtx;
            const notes = (document.getElementById('ueErrorNotes').value || '').trim();
            const diagLines = [
                `App / Tool:       ${c.appName}`,
                `Installed:        ${c.installedVer}`,
                `Reported Latest:  ${c.latestVer}`,
                `Catalog Source:   ${c.source}`,
                `Install Method:   ${c.method}`
            ];
            if (c.updateCmd) {
                diagLines.push(`Update Command:   ${c.updateCmd}`);
            }
            diagLines.push(`macOS Version:    {{MAC_OS}}`);
            diagLines.push(`App Mechanic:     v{{APP_VERSION}}`);
            if (notes) {
                diagLines.push('');
                diagLines.push('Error Output / Notes:');
                diagLines.push(notes);
            }
            const diagText = diagLines.join('\\n');
            document.getElementById('ueDiagnosticBox').textContent = diagText;

            const ghTitle = `[Update Error] ${c.appName}: Failed updating ${c.installedVer} -> ${c.latestVer} (${c.method})`;
            const ghLines = [
                '### Update / Launch Error Report',
                '',
                '| Field | Value |',
                '| :--- | :--- |',
                `| **Application / Tool** | ${c.appName} |`,
                `| **Installed Version** | ${c.installedVer} |`,
                `| **Reported Latest Version** | ${c.latestVer} |`,
                `| **Catalog Source** | ${c.source} |`,
                `| **Install Method** | ${c.method} |`,
                c.updateCmd ? `| **Update Command** | \\`${c.updateCmd}\\` |` : null,
                '| **macOS Version** | {{MAC_OS}} |',
                '| **App Mechanic Version** | v{{APP_VERSION}} |',
                '',
                '**Error Output / Details:**',
                '```',
                notes || '(Paste terminal or update error output here)',
                '```'
            ].filter(Boolean);
            const ghBody = ghLines.join('\\n');
            document.getElementById('ueGithubBtn').href = `https://github.com/liederdigital/app-mechanic/issues/new?title=${encodeURIComponent(ghTitle)}&body=${encodeURIComponent(ghBody)}`;

            const emailSubject = `App Mechanic Update Error: ${c.appName} (${c.installedVer} -> ${c.latestVer})`;
            const emailBody = ['Hi Lieder Digital team,', '', `I ran into an error updating ${c.appName} in App Mechanic:`, '', diagText].join('\\n');
            document.getElementById('ueEmailBtn').href = `mailto:appsupport@liederdigital.com?subject=${encodeURIComponent(emailSubject)}&body=${encodeURIComponent(emailBody)}`;
        }

        function copyUpdateErrorDiag(btn) {
            const text = document.getElementById('ueDiagnosticBox').textContent;
            navigator.clipboard.writeText(text).then(() => {
                const orig = btn.textContent;
                btn.textContent = '✓ Copied!';
                setTimeout(() => { btn.textContent = orig; }, 1600);
            });
        }

        function saveUpdateErrorLocal(btn) {
            const c = currentUpdateErrorCtx;
            const notes = (document.getElementById('ueErrorNotes').value || '').trim();
            const url = `/api/log_error?app=${encodeURIComponent(c.appName)}&installed=${encodeURIComponent(c.installedVer)}&latest=${encodeURIComponent(c.latestVer)}&source=${encodeURIComponent(c.source)}&method=${encodeURIComponent(c.method)}&cmd=${encodeURIComponent(c.updateCmd)}&notes=${encodeURIComponent(notes)}`;
            fetch(url)
                .then(res => res.json())
                .then(res => {
                    if (res.status === 'success') {
                        btn.textContent = '✓ Logged to update_errors.json!';
                    } else {
                        alert('Failed to log error: ' + res.message);
                    }
                })
                .catch(err => {
                    console.error('Failed to log error:', err);
                });
        }

        function unflagFalseAlarm(appName) {
            fetch(`/api/unflag_false_alarm?app=${encodeURIComponent(appName)}`)
                .then(res => res.json())
                .then(res => {
                    if (res.status === 'success') {
                        triggerRefresh();
                    } else {
                        alert('Failed to unflag: ' + res.message);
                    }
                })
                .catch(err => {
                    console.error('Failed to unflag:', err);
                });
        }

        function launchApp(appName, masId = null) {
            let url = '/api/launch?app=' + encodeURIComponent(appName);
            if (masId) {
                url += '&mas_id=' + encodeURIComponent(masId);
            }
            fetch(url)
                .then(res => res.json())
                .then(res => {
                    if (res.status !== 'success') {
                        console.error('Launch failed:', res.message);
                        alert('Failed to launch ' + appName + ': ' + res.message);
                    }
                })
                .catch(err => {
                    console.error('Failed to launch:', err);
                    alert('Failed to launch ' + appName);
                });
        }

        function updateCliApp(appName, method, customCmd = '') {
            let url = `/api/update_cli?app=${encodeURIComponent(appName)}&method=${encodeURIComponent(method)}&cmd=${encodeURIComponent(customCmd)}`;
            fetch(url)
                .then(res => res.json())
                .then(res => {
                    if (res.status !== 'success') {
                        console.error('Update failed:', res.message);
                        alert('Failed to update ' + appName + ': ' + res.message);
                    }
                })
                .catch(err => {
                    console.error('Failed to update:', err);
                    alert('Failed to update ' + appName);
                });
        }

        function triggerRefresh() {
            const btn = document.getElementById('btnRefresh');
            btn.classList.add('loading');
            btn.disabled = true;

            fetch('/api/scan')
                .then(async res => {
                    if (res.status === 429) {
                        const data = await res.json();
                        alert(data.message);
                        document.getElementById('unlockModal').style.display = 'flex';
                        throw new Error('Limit reached');
                    }
                    return res.json();
                })
                .then(res => {
                    updateUI(res.data, res.scan_time, res.history);
                })
                .catch(err => {
                    if (err.message !== 'Limit reached') {
                        console.error('Scan failed:', err);
                        alert('Scan failed. Please check the terminal output.');
                    }
                })
                .finally(() => {
                    btn.classList.remove('loading');
                    btn.disabled = false;
                });
        }

        // Real-time Search functionality
        const searchInput = document.getElementById('searchInput');
        searchInput.addEventListener('input', () => filterRows());

        function filterApps(filterType) {
            currentFilter = filterType;
            
            document.querySelectorAll('.filter-buttons .btn').forEach(btn => {
                btn.classList.remove('active');
            });
            if (filterType === 'all') document.getElementById('btnAll').classList.add('active');
            if (filterType === 'outdated') document.getElementById('btnOutdated').classList.add('active');
            if (filterType === 'up_to_date') document.getElementById('btnUpToDate').classList.add('active');
            if (filterType === 'unchecked' && document.getElementById('btnUnchecked')) document.getElementById('btnUnchecked').classList.add('active');
            if (filterType === 'ignored') document.getElementById('btnIgnored').classList.add('active');
            if (filterType === 'false_alarm' && document.getElementById('btnFalseAlarm')) document.getElementById('btnFalseAlarm').classList.add('active');

            filterRows();
        }

        function filterRows() {
            const searchQuery = searchInput.value.toLowerCase().trim();
            const rows = document.querySelectorAll('.app-row');

            rows.forEach(row => {
                const appName = row.querySelector('.app-name-cell').textContent.toLowerCase();
                const appStatus = row.getAttribute('data-status');
                
                const matchesSearch = appName.includes(searchQuery);
                const matchesFilter = (currentFilter === 'all') || (appStatus === currentFilter) || (currentFilter === 'up_to_date' && appStatus === 'false_alarm');

                if (matchesSearch && matchesFilter) {
                    row.style.display = '';
                } else {
                    row.style.display = 'none';
                }
            });

            const tableWrap = document.querySelector('.table-responsive');
            if (tableWrap) tableWrap.scrollLeft = 0;
        }

        function openSelfUpdateModal() {
            const modal = document.getElementById('selfUpdateModal');
            if (modal) modal.style.display = 'flex';
        }

        let currentBrowserUpdateUrl = '';

        function openBrowserUpdateModal(profileId, appName, installedVer, latestVer, status) {
            const profile = BROWSER_PROFILES[profileId] || activeBrowserProfile;
            if (!profile) return;

            const displayName = appName || profile.name;
            const titleEl = document.getElementById('browserModalTitle');
            const pillEl = document.getElementById('browserModalVersionPill');
            const introEl = document.getElementById('browserModalIntro');
            const urlBox = document.getElementById('browserModalUrlBox');
            const urlText = document.getElementById('browserModalUrlText');
            const copyBtn = document.getElementById('browserModalCopyBtn');
            const stepsEl = document.getElementById('browserModalSteps');
            const safariBtn = document.getElementById('browserModalSafariBtn');

            titleEl.textContent = `How to Update ${displayName}`;
            if (status === 'outdated' && installedVer && latestVer) {
                pillEl.textContent = `${installedVer} ➔ ${latestVer}`;
                pillEl.style.display = 'inline-block';
                introEl.innerHTML = `App Mechanic is currently open inside <strong style="color: var(--text-primary);">${escapeHtmlAttr(displayName)}</strong>, so clicking Launch wouldn't trigger an update. Here's the quickest way to update it:`;
            } else {
                pillEl.style.display = 'none';
                introEl.innerHTML = `App Mechanic is currently open inside <strong style="color: var(--text-primary);">${escapeHtmlAttr(displayName)}</strong>. You can check for updates anytime using the steps below:`;
            }

            currentBrowserUpdateUrl = profile.updateUrl || '';
            if (profile.updateUrl) {
                urlText.textContent = profile.updateUrl;
                copyBtn.textContent = '📋 Copy URL';
                urlBox.style.display = 'flex';
            } else {
                urlBox.style.display = 'none';
            }

            safariBtn.style.display = profile.isSafari ? 'block' : 'none';

            const steps = [];
            if (profile.isSafari) {
                steps.push(`Click <strong>⚙️ Open macOS Software Update</strong> below (or open <strong>${escapeHtmlAttr(profile.menuPath)}</strong>).`);
                steps.push(`Install any available Safari or macOS update listed there.`);
                steps.push(`If Safari restarts, reopen App Mechanic anytime from the <strong>Menu Bar icon</strong>.`);
            } else if (profile.updateUrl) {
                steps.push(`Click <strong>📋 Copy URL</strong> above, open a new tab (<code>⌘T</code>), paste <code>${escapeHtmlAttr(profile.updateUrl)}</code> into the address bar, and press <strong>Return</strong> — or choose <strong>${escapeHtmlAttr(profile.menuPath)}</strong> in the macOS menu bar.`);
                steps.push(`${escapeHtmlAttr(displayName)} will automatically check for and download any available update.`);
                steps.push(`Click <strong>Relaunch</strong> when prompted. <em>This closes the App Mechanic tab — reopen it anytime from the Menu Bar icon.</em>`);
            } else {
                steps.push(`In the macOS menu bar at the top of your screen, choose <strong>${escapeHtmlAttr(profile.menuPath)}</strong>.`);
                steps.push(`${escapeHtmlAttr(displayName)} will check for and download any available update.`);
                steps.push(`Restart ${escapeHtmlAttr(displayName)} when prompted. <em>Reopen App Mechanic anytime from the Menu Bar icon.</em>`);
            }

            stepsEl.innerHTML = steps.map((html, idx) => `
                <div style="display: flex; gap: 0.75rem; align-items: flex-start;">
                    <span style="background: rgba(59, 130, 246, 0.2); color: #93c5fd; font-weight: 700; min-width: 24px; height: 24px; border-radius: 50%; display: inline-flex; align-items: center; justify-content: center; font-size: 0.78rem; margin-top: 0.1rem;">${idx + 1}</span>
                    <div>${html}</div>
                </div>
            `).join('');

            document.getElementById('browserUpdateModal').style.display = 'flex';
        }

        function copyBrowserUpdateUrl(btn) {
            if (!currentBrowserUpdateUrl) return;
            const markCopied = () => {
                btn.textContent = '✓ Copied!';
                setTimeout(() => { btn.textContent = '📋 Copy URL'; }, 2000);
            };
            if (navigator.clipboard && navigator.clipboard.writeText) {
                navigator.clipboard.writeText(currentBrowserUpdateUrl).then(markCopied).catch(() => {
                    fallbackCopyText(currentBrowserUpdateUrl, markCopied);
                });
            } else {
                fallbackCopyText(currentBrowserUpdateUrl, markCopied);
            }
        }

        function fallbackCopyText(text, onSuccess) {
            const ta = document.createElement('textarea');
            ta.value = text;
            ta.style.position = 'fixed';
            ta.style.opacity = '0';
            document.body.appendChild(ta);
            ta.select();
            try {
                document.execCommand('copy');
                if (onSuccess) onSuccess();
            } catch (e) {
                prompt('Copy this URL into a new tab:', text);
            }
            document.body.removeChild(ta);
        }

        function openMacSoftwareUpdate(btn) {
            if (btn) btn.disabled = true;
            fetch('/api/open_software_update')
                .then(res => res.json())
                .then(res => {
                    if (res.status !== 'success') {
                        alert('Could not open System Settings: ' + (res.message || 'Unknown error'));
                    }
                })
                .catch(() => alert('Could not communicate with App Mechanic server.'))
                .finally(() => { if (btn) btn.disabled = false; });
        }

        document.addEventListener('keydown', (e) => {
            if (e.key === 'Escape') {
                ['browserUpdateModal', 'selfUpdateModal', 'unlockModal', 'falseAlarmModal', 'updateErrorModal'].forEach(id => {
                    const el = document.getElementById(id);
                    if (el && el.style.display === 'flex') el.style.display = 'none';
                });
            }
        });

        function quitServer() {
            if (confirm("Are you sure you want to quit the App Mechanic server?")) {
                fetch('/api/quit').then(() => {
                    document.body.innerHTML = '<div style="display:flex; flex-direction:column; height:100vh; align-items:center; justify-content:center; text-align:center;"><h2>App Mechanic Server Stopped.</h2><p style="color: var(--text-secondary); margin-top: 1rem;">You can safely close this tab or window.</p></div>';
                }).catch(err => {
                    console.error('Failed to quit:', err);
                });
            }
        }

        // Keep the background server alive while this tab is open, and let it shut down
        // cleanly if all browser tabs are closed (with a grace period for page refreshes).
        function sendHeartbeat() {
            fetch('/api/heartbeat', { method: 'GET', cache: 'no-store' }).catch(() => {});
        }
        sendHeartbeat();
        setInterval(sendHeartbeat, 10000);
        document.addEventListener('visibilitychange', () => {
            if (!document.hidden) sendHeartbeat();
        });
        window.addEventListener('pagehide', () => {
            if (navigator.sendBeacon) {
                navigator.sendBeacon('/api/tab_closed');
            }
        });

        // Initial load of cached data (polls while initial background startup scan is running)
        function loadInitialData() {
            fetch('/api/data')
                .then(res => res.json())
                .then(res => {
                    const scanModal = document.getElementById('initialScanModal');
                    const btn = document.getElementById('btnRefresh');
                    if (res.scanning && (!res.data || res.data.length === 0)) {
                        if (scanModal) scanModal.style.display = 'flex';
                        if (btn) {
                            btn.classList.add('loading');
                            btn.disabled = true;
                        }
                        document.getElementById('lblScanTime').textContent = 'Scanning now...';
                        setTimeout(loadInitialData, 1000);
                    } else {
                        if (scanModal) scanModal.style.display = 'none';
                        if (btn) {
                            btn.classList.remove('loading');
                            btn.disabled = false;
                        }
                        updateUI(res.data, res.scan_time, res.history);
                    }
                })
                .catch(() => {
                    setTimeout(loadInitialData, 1500);
                });
        }
        loadInitialData();

        // Check for App Mechanic self-updates
        fetch('https://api.github.com/repos/liederdigital/app-mechanic/releases/latest')
            .then(res => res.json())
            .then(data => {
                if (data.tag_name) {
                    const currentVersion = "v{{APP_VERSION}}";
                    
                    // Simple semver comparison: splits vX.Y.Z into arrays and compares numerically
                    const parseVersion = (v) => v.replace(/^v/, '').split('.').map(Number);
                    const v1 = parseVersion(data.tag_name);
                    const v2 = parseVersion(currentVersion);
                    
                    let isNewer = false;
                    for (let i = 0; i < Math.max(v1.length, v2.length); i++) {
                        const num1 = v1[i] || 0;
                        const num2 = v2[i] || 0;
                        if (num1 > num2) { isNewer = true; break; }
                        if (num1 < num2) { break; }
                    }

                    // Prefer direct Signed.zip asset link when available, falling back to release page
                    let downloadUrl = data.html_url || 'https://github.com/liederdigital/app-mechanic/releases/latest';
                    if (Array.isArray(data.assets)) {
                        const zipAsset = data.assets.find(a => a.name && a.name.endsWith('.zip') && a.browser_download_url);
                        if (zipAsset) downloadUrl = zipAsset.browser_download_url;
                    }
                    const dlBtn = document.getElementById('selfUpdateDownloadBtn');
                    if (dlBtn) {
                        dlBtn.href = downloadUrl;
                        dlBtn.textContent = `⬇️ Download App Mechanic ${data.tag_name} (.zip)`;
                    }
                    
                    if (isNewer) {
                        document.getElementById('app-update-notice').style.display = 'inline';
                        const headerPill = document.getElementById('header-update-pill');
                        const headerVer = document.getElementById('header-latest-ver');
                        if (headerVer) headerVer.textContent = data.tag_name;
                        if (headerPill) headerPill.style.display = 'inline-flex';
                        const statusTxt = document.getElementById('selfUpdateStatusText');
                        if (statusTxt) {
                            statusTxt.innerHTML = `<span style="color: var(--accent-red); font-weight: 600;">🔴 Update Available:</span> You are running <strong style="color: var(--text-primary);">v{{APP_VERSION}}</strong> and <strong style="color: #6ee7b7;">${data.tag_name}</strong> is ready to install! Follow these 4 steps:`;
                        }
                    } else {
                        const statusTxt = document.getElementById('selfUpdateStatusText');
                        if (statusTxt) {
                            statusTxt.innerHTML = `<span style="color: var(--accent-green); font-weight: 600;">🟢 Up to Date:</span> You are running the latest version (<strong style="color: var(--text-primary);">v{{APP_VERSION}}</strong>). Whenever a new version comes out, here is how to update:`;
                        }
                    }
                }
            }).catch(e => console.error("Could not check for App Mechanic updates:", e));
    </script>
</body>
</html>
"""
    # Replace template tokens
    template = template.replace("{{PCT}}", str(pct))
    template = template.replace("{{OUTDATED}}", str(outdated))
    template = template.replace("{{IGNORED}}", str(ignored))
    template = template.replace("{{UP_TO_DATE}}", str(up_to_date))
    template = template.replace("{{TOTAL}}", str(total))
    template = template.replace("{{TIME_STR}}", str(last_scan_time))
    template = template.replace("{{STROKE_OFFSET}}", str(stroke_offset))
    template = template.replace("{{HISTORY_JSON}}", json.dumps(load_history()))
    template = template.replace("{{MAC_OS}}", mac_os_version)
    template = template.replace("{{MAC_OS_UPDATE_BADGE}}", mac_os_update_badge)
    template = template.replace("{{APP_VERSION}}", APP_VERSION)
    template = template.replace("{{IS_PRO_UNLOCKED}}", "true" if is_pro_unlocked() else "false")
    return template

class DashboardHTTPRequestHandler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        return

    def do_POST(self):
        if self.path == '/api/tab_closed':
            mark_tab_closed()
            self.send_response(200)
            self.send_header('Content-type', 'application/json')
            self.end_headers()
            self.wfile.write(json.dumps({"status": "ok"}).encode('utf-8'))
        elif self.path == '/api/heartbeat':
            mark_client_activity()
            self.send_response(200)
            self.send_header('Content-type', 'application/json')
            self.end_headers()
            self.wfile.write(json.dumps({"status": "ok"}).encode('utf-8'))
        else:
            self.send_response(404)
            self.end_headers()

    def do_GET(self):
        global cached_scan_data, last_scan_time, is_scanning
        if self.path != '/api/quit':
            mark_client_activity()
        if self.path == '/api/heartbeat':
            self.send_response(200)
            self.send_header('Content-type', 'application/json')
            self.end_headers()
            self.wfile.write(json.dumps({"status": "ok"}).encode('utf-8'))
            return
        if self.path == '/':
            self.send_response(200)
            self.send_header('Content-type', 'text/html; charset=utf-8')
            self.end_headers()
            self.wfile.write(get_html_content().encode('utf-8'))
        elif self.path == '/api/data':
            self.send_response(200)
            self.send_header('Content-type', 'application/json')
            self.end_headers()
            response = {
                "data": cached_scan_data,
                "scan_time": last_scan_time,
                "history": load_history(),
                "scanning": is_scanning
            }
            self.wfile.write(json.dumps(response).encode('utf-8'))
        elif self.path == '/api/scan':
            if not check_and_increment_scan_usage():
                self.send_response(429)
                self.send_header('Content-type', 'application/json')
                self.end_headers()
                self.wfile.write(json.dumps({"status": "error", "message": "You have reached your free scan limit of 5 scans. Please upgrade to Pro to continue scanning."}).encode('utf-8'))
                return
            new_data = run_scan()
            self.send_response(200)
            self.send_header('Content-type', 'application/json')
            self.end_headers()
            response = {
                "data": new_data,
                "scan_time": last_scan_time,
                "history": load_history()
            }
            self.wfile.write(json.dumps(response).encode('utf-8'))
        elif self.path == '/api/quit':
            self.send_response(200)
            self.send_header('Content-type', 'application/json')
            self.end_headers()
            self.wfile.write(json.dumps({"status": "shutting down"}).encode('utf-8'))
            request_shutdown("user clicked Quit")
        elif self.path.startswith('/api/launch'):
            if not is_pro_unlocked():
                self.send_response(403)
                self.send_header('Content-type', 'application/json')
                self.end_headers()
                self.wfile.write(json.dumps({"status": "error", "message": "Pro license required"}).encode('utf-8'))
                return
            from urllib.parse import urlparse, parse_qs
            query_components = parse_qs(urlparse(self.path).query)
            app_name = query_components.get('app', [''])[0]
            mas_id = query_components.get('mas_id', [''])[0]
            if app_name or mas_id:
                try:
                    if mas_id and mas_id != "0":
                        subprocess.Popen(["open", f"macappstore://apps.apple.com/app/id{mas_id}"])
                    else:
                        app_path = os.path.join("/Applications", f"{app_name}.app")
                        sub_path = os.path.join("/Applications", app_name, f"{app_name}.app")
                        if os.path.exists(app_path):
                            target = app_path
                        elif os.path.exists(sub_path):
                            target = sub_path
                        else:
                            target = app_name
                        subprocess.Popen(["open", "-a", target], env=clean_subprocess_env())
                    self.send_response(200)
                    self.send_header('Content-type', 'application/json')
                    self.end_headers()
                    self.wfile.write(json.dumps({"status": "success"}).encode('utf-8'))
                except Exception as e:
                    self.send_response(500)
                    self.send_header('Content-type', 'application/json')
                    self.end_headers()
                    self.wfile.write(json.dumps({"status": "error", "message": str(e)}).encode('utf-8'))
            else:
                self.send_response(400)
                self.send_header('Content-type', 'application/json')
                self.end_headers()
                self.wfile.write(json.dumps({"status": "error", "message": "Missing app parameter"}).encode('utf-8'))
        elif self.path == '/api/open_software_update':
            try:
                subprocess.Popen(["open", "x-apple.systempreferences:com.apple.Software-Update-Settings.extension"])
                self.send_response(200)
                self.send_header('Content-type', 'application/json')
                self.end_headers()
                self.wfile.write(json.dumps({"status": "success"}).encode('utf-8'))
            except Exception as e:
                self.send_response(500)
                self.send_header('Content-type', 'application/json')
                self.end_headers()
                self.wfile.write(json.dumps({"status": "error", "message": str(e)}).encode('utf-8'))
        elif self.path.startswith('/api/update_cli'):
            if not is_pro_unlocked():
                self.send_response(403)
                self.send_header('Content-type', 'application/json')
                self.end_headers()
                self.wfile.write(json.dumps({"status": "error", "message": "Pro license required"}).encode('utf-8'))
                return
            from urllib.parse import urlparse, parse_qs
            query_components = parse_qs(urlparse(self.path).query)
            app_name = query_components.get('app', [''])[0]
            install_method = query_components.get('method', [''])[0]
            custom_cmd = query_components.get('cmd', [''])[0]
            if app_name and install_method:
                cmd = ""
                if install_method == "NPM":
                    cmd = build_npm_update_cmd(app_name)
                elif install_method == "Pipx":
                    cmd = f"pipx upgrade {app_name}"
                elif install_method == "uv":
                    cmd = f"uv tool upgrade {app_name}"
                elif install_method == "Homebrew CLI":
                    cmd = custom_cmd if custom_cmd else f"brew upgrade {app_name}"
                elif install_method == "AI CLI" and custom_cmd:
                    cmd = custom_cmd
                
                if cmd:
                    if any(tok in cmd for tok in ("npm ", "npx ", "node ", "openclaw-safe-update")):
                        cmd = wrap_cli_cmd_with_node_path(cmd)
                    try:
                        escaped_cmd = cmd.replace('\\', '\\\\').replace('"', '\\"')
                        applescript = f'''
                        tell application "Terminal"
                            activate
                            do script "{escaped_cmd}"
                        end tell
                        '''
                        subprocess.Popen(["osascript", "-e", applescript], env=clean_subprocess_env())
                        self.send_response(200)
                        self.send_header('Content-type', 'application/json')
                        self.end_headers()
                        self.wfile.write(json.dumps({"status": "success"}).encode('utf-8'))
                    except Exception as e:
                        self.send_response(500)
                        self.send_header('Content-type', 'application/json')
                        self.end_headers()
                        self.wfile.write(json.dumps({"status": "error", "message": str(e)}).encode('utf-8'))
                else:
                    self.send_response(400)
                    self.send_header('Content-type', 'application/json')
                    self.end_headers()
                    self.wfile.write(json.dumps({"status": "error", "message": "Unsupported install method"}).encode('utf-8'))
            else:
                self.send_response(400)
                self.send_header('Content-type', 'application/json')
                self.end_headers()
                self.wfile.write(json.dumps({"status": "error", "message": "Missing parameters"}).encode('utf-8'))
        elif self.path.startswith('/api/log_error'):
            from urllib.parse import urlparse, parse_qs
            query_components = parse_qs(urlparse(self.path).query)
            app_name = query_components.get('app', [''])[0]
            installed_v = query_components.get('installed', [''])[0]
            latest_v = query_components.get('latest', [''])[0]
            source = query_components.get('source', [''])[0]
            method = query_components.get('method', [''])[0]
            cmd = query_components.get('cmd', [''])[0]
            notes = query_components.get('notes', [''])[0]
            if app_name:
                try:
                    os.makedirs(HISTORY_DIR, exist_ok=True)
                    err_file = os.path.join(HISTORY_DIR, "update_errors.json")
                    err_data = []
                    if os.path.exists(err_file):
                        try:
                            with open(err_file, 'r') as f:
                                loaded = json.load(f)
                                if isinstance(loaded, list):
                                    err_data = loaded
                        except Exception:
                            pass
                    err_data.append({
                        "app": app_name,
                        "installed": installed_v,
                        "reported_latest": latest_v,
                        "source": source,
                        "install_method": method,
                        "update_cmd": cmd,
                        "notes": notes,
                        "macos_version": platform.mac_ver()[0],
                        "app_mechanic_version": APP_VERSION,
                        "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                    })
                    err_data = err_data[-100:]
                    with open(err_file, 'w') as f:
                        json.dump(err_data, f, indent=2)
                    self.send_response(200)
                    self.send_header('Content-type', 'application/json')
                    self.end_headers()
                    self.wfile.write(json.dumps({"status": "success"}).encode('utf-8'))
                except Exception as e:
                    self.send_response(500)
                    self.send_header('Content-type', 'application/json')
                    self.end_headers()
                    self.wfile.write(json.dumps({"status": "error", "message": str(e)}).encode('utf-8'))
            else:
                self.send_response(400)
                self.send_header('Content-type', 'application/json')
                self.end_headers()
                self.wfile.write(json.dumps({"status": "error", "message": "Missing app parameter"}).encode('utf-8'))
        elif self.path.startswith('/api/ignore'):
            if not is_pro_unlocked():
                self.send_response(403)
                self.send_header('Content-type', 'application/json')
                self.end_headers()
                self.wfile.write(json.dumps({"status": "error", "message": "Pro license required"}).encode('utf-8'))
                return
            from urllib.parse import urlparse, parse_qs
            query_components = parse_qs(urlparse(self.path).query)
            app_name = query_components.get('app', [''])[0]
            version = query_components.get('version', [''])[0]
            if app_name and version:
                try:
                    ignore_file = os.path.join(HISTORY_DIR, "ignored_releases.json")
                    ignored = {}
                    if os.path.exists(ignore_file):
                        with open(ignore_file, 'r') as f:
                            ignored = json.load(f)
                    ignored[app_name] = version
                    with open(ignore_file, 'w') as f:
                        json.dump(ignored, f)
                    self.send_response(200)
                    self.send_header('Content-type', 'application/json')
                    self.end_headers()
                    self.wfile.write(json.dumps({"status": "success"}).encode('utf-8'))
                except Exception as e:
                    self.send_response(500)
                    self.send_header('Content-type', 'application/json')
                    self.end_headers()
                    self.wfile.write(json.dumps({"status": "error", "message": str(e)}).encode('utf-8'))
            else:
                self.send_response(400)
                self.send_header('Content-type', 'application/json')
                self.end_headers()
                self.wfile.write(json.dumps({"status": "error", "message": "Missing parameters"}).encode('utf-8'))
        elif self.path.startswith('/api/unignore'):
            if not is_pro_unlocked():
                self.send_response(403)
                self.send_header('Content-type', 'application/json')
                self.end_headers()
                self.wfile.write(json.dumps({"status": "error", "message": "Pro license required"}).encode('utf-8'))
                return
            from urllib.parse import urlparse, parse_qs
            query_components = parse_qs(urlparse(self.path).query)
            app_name = query_components.get('app', [''])[0]
            if app_name:
                try:
                    ignore_file = os.path.join(HISTORY_DIR, "ignored_releases.json")
                    ignored = {}
                    if os.path.exists(ignore_file):
                        with open(ignore_file, 'r') as f:
                            ignored = json.load(f)
                    if app_name in ignored:
                        del ignored[app_name]
                        with open(ignore_file, 'w') as f:
                            json.dump(ignored, f)
                    self.send_response(200)
                    self.send_header('Content-type', 'application/json')
                    self.end_headers()
                    self.wfile.write(json.dumps({"status": "success"}).encode('utf-8'))
                except Exception as e:
                    self.send_response(500)
                    self.send_header('Content-type', 'application/json')
                    self.end_headers()
                    self.wfile.write(json.dumps({"status": "error", "message": str(e)}).encode('utf-8'))
            else:
                self.send_response(400)
                self.send_header('Content-type', 'application/json')
                self.end_headers()
                self.wfile.write(json.dumps({"status": "error", "message": "Missing parameters"}).encode('utf-8'))
        elif self.path.startswith('/api/false_alarm'):
            if not is_pro_unlocked():
                self.send_response(403)
                self.send_header('Content-type', 'application/json')
                self.end_headers()
                self.wfile.write(json.dumps({"status": "error", "message": "Pro license required"}).encode('utf-8'))
                return
            from urllib.parse import urlparse, parse_qs
            query_components = parse_qs(urlparse(self.path).query)
            app_name = query_components.get('app', [''])[0]
            installed_v = query_components.get('installed', [''])[0]
            latest_v = query_components.get('latest', [''])[0]
            source = query_components.get('source', [''])[0]
            method = query_components.get('method', [''])[0]
            if app_name:
                try:
                    if not os.path.exists(HISTORY_DIR):
                        os.makedirs(HISTORY_DIR)
                    fa_file = os.path.join(HISTORY_DIR, "false_alarms.json")
                    fa_data = {}
                    if os.path.exists(fa_file):
                        with open(fa_file, 'r') as f:
                            fa_data = json.load(f)
                    fa_data[app_name] = {
                        "installed": installed_v,
                        "reported_latest": latest_v,
                        "source": source,
                        "install_method": method,
                        "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                    }
                    with open(fa_file, 'w') as f:
                        json.dump(fa_data, f, indent=2)
                    self.send_response(200)
                    self.send_header('Content-type', 'application/json')
                    self.end_headers()
                    self.wfile.write(json.dumps({"status": "success"}).encode('utf-8'))
                except Exception as e:
                    self.send_response(500)
                    self.send_header('Content-type', 'application/json')
                    self.end_headers()
                    self.wfile.write(json.dumps({"status": "error", "message": str(e)}).encode('utf-8'))
            else:
                self.send_response(400)
                self.send_header('Content-type', 'application/json')
                self.end_headers()
                self.wfile.write(json.dumps({"status": "error", "message": "Missing parameters"}).encode('utf-8'))
        elif self.path.startswith('/api/unflag_false_alarm'):
            if not is_pro_unlocked():
                self.send_response(403)
                self.send_header('Content-type', 'application/json')
                self.end_headers()
                self.wfile.write(json.dumps({"status": "error", "message": "Pro license required"}).encode('utf-8'))
                return
            from urllib.parse import urlparse, parse_qs
            query_components = parse_qs(urlparse(self.path).query)
            app_name = query_components.get('app', [''])[0]
            if app_name:
                try:
                    fa_file = os.path.join(HISTORY_DIR, "false_alarms.json")
                    fa_data = {}
                    if os.path.exists(fa_file):
                        with open(fa_file, 'r') as f:
                            fa_data = json.load(f)
                    if app_name in fa_data:
                        del fa_data[app_name]
                        with open(fa_file, 'w') as f:
                            json.dump(fa_data, f, indent=2)
                    self.send_response(200)
                    self.send_header('Content-type', 'application/json')
                    self.end_headers()
                    self.wfile.write(json.dumps({"status": "success"}).encode('utf-8'))
                except Exception as e:
                    self.send_response(500)
                    self.send_header('Content-type', 'application/json')
                    self.end_headers()
                    self.wfile.write(json.dumps({"status": "error", "message": str(e)}).encode('utf-8'))
            else:
                self.send_response(400)
                self.send_header('Content-type', 'application/json')
                self.end_headers()
                self.wfile.write(json.dumps({"status": "error", "message": "Missing parameters"}).encode('utf-8'))
        elif self.path.startswith('/api/activate'):
            from urllib.parse import urlparse, parse_qs
            query_components = parse_qs(urlparse(self.path).query)
            key = query_components.get('key', [''])[0].strip()
            if not key:
                self.send_response(400)
                self.send_header('Content-type', 'application/json')
                self.end_headers()
                self.wfile.write(json.dumps({"status": "error", "message": "No key provided"}).encode('utf-8'))
                return

            try:
                # Call Gumroad API
                import urllib.parse
                import urllib.request
                
                data = urllib.parse.urlencode({"product_id": GUMROAD_PRODUCT_ID, "license_key": key}).encode('utf-8')
                req = urllib.request.Request("https://api.gumroad.com/v2/licenses/verify", data=data)
                
                try:
                    with urllib.request.urlopen(req, timeout=10, context=catalog_tls_context()) as response:
                        res_data = json.loads(response.read().decode('utf-8'))
                        purchase = res_data.get("purchase")
                        if res_data.get("success") is True and isinstance(purchase, dict) and purchase.get("refunded") is False:
                            # Valid!
                            with open(LICENSE_FILE, 'w') as f:
                                json.dump({"valid": True, "key": key}, f)
                            run_scan()
                            self.send_response(200)
                            self.send_header('Content-type', 'application/json')
                            self.end_headers()
                            self.wfile.write(json.dumps({"status": "success"}).encode('utf-8'))
                        else:
                            self.send_response(400)
                            self.send_header('Content-type', 'application/json')
                            self.end_headers()
                            self.wfile.write(json.dumps({"status": "error", "message": "Invalid or refunded license key."}).encode('utf-8'))
                except urllib.error.HTTPError as e:
                    self.send_response(400)
                    self.send_header('Content-type', 'application/json')
                    self.end_headers()
                    self.wfile.write(json.dumps({"status": "error", "message": "Invalid license key."}).encode('utf-8'))
            except Exception as e:
                self.send_response(500)
                self.send_header('Content-type', 'application/json')
                self.end_headers()
                self.wfile.write(json.dumps({"status": "error", "message": "Failed to connect to licensing server"}).encode('utf-8'))
        else:
            self.send_response(404)
            self.end_headers()

class ThreadedTCPServer(socketserver.ThreadingMixIn, socketserver.TCPServer):
    allow_reuse_address = True
    daemon_threads = True

# Lifecycle & Heartbeat state
client_ever_connected = False
last_client_activity = 0.0
tab_closed_at = None
_active_httpd = None
_shutdown_requested = threading.Event()
_lifecycle_lock = threading.Lock()
_app_port = 8000

HEARTBEAT_IDLE_TIMEOUT = 90.0   # Auto-exit if no heartbeat for 90s (tolerates background tab throttling)
TAB_CLOSED_GRACE = 15.0         # Auto-exit 15s after tab close unless refreshed / reopened / another tab pings

def mark_client_activity():
    global client_ever_connected, last_client_activity, tab_closed_at
    with _lifecycle_lock:
        client_ever_connected = True
        last_client_activity = time.monotonic()
        tab_closed_at = None

def mark_tab_closed():
    global tab_closed_at
    with _lifecycle_lock:
        tab_closed_at = time.monotonic()

def open_dashboard(port=None):
    target_port = port or _app_port
    mark_client_activity()
    subprocess.Popen(['open', f'http://localhost:{target_port}'])

def request_shutdown(reason=""):
    if _shutdown_requested.is_set():
        return
    _shutdown_requested.set()
    if reason:
        print(f"Shutting down App Mechanic ({reason})...")

    def _stop():
        time.sleep(0.15)
        if _active_httpd is not None:
            try:
                _active_httpd.shutdown()
            except Exception:
                pass
        try:
            from AppKit import NSApplication
            from PyObjCTools import AppHelper
            app = NSApplication.sharedApplication()
            if app is not None:
                AppHelper.callAfter(app.terminate_, None)
        except Exception:
            pass

    threading.Thread(target=_stop, daemon=True).start()

def _heartbeat_watchdog():
    """Shut down the background server automatically when no browser tab remains open."""
    while not _shutdown_requested.is_set():
        _shutdown_requested.wait(2.0)
        if _shutdown_requested.is_set():
            break
        if is_scanning:
            continue
        now = time.monotonic()
        with _lifecycle_lock:
            connected = client_ever_connected
            last_act = last_client_activity
            closed_at = tab_closed_at
        if closed_at is not None and (now - closed_at) >= TAB_CLOSED_GRACE:
            request_shutdown("browser tab closed")
            break
        if connected and (now - last_act) >= HEARTBEAT_IDLE_TIMEOUT:
            request_shutdown("no active browser heartbeat")
            break

def _run_cocoa_app(port=8000):
    """Run a lightweight macOS NSApplication loop so LaunchServices relaunches reopen the dashboard
    instead of showing 'The application App Mechanic is not open anymore', and provide a menu bar icon."""
    import objc
    from Foundation import NSObject
    from AppKit import (
        NSApplication,
        NSApplicationActivationPolicyAccessory,
        NSImage,
        NSMenu,
        NSMenuItem,
        NSStatusBar,
        NSTerminateNow,
        NSVariableStatusItemLength,
    )

    class AppMechanicAppDelegate(NSObject):
        def applicationDidFinishLaunching_(self, notification):
            self.status_item = NSStatusBar.systemStatusBar().statusItemWithLength_(NSVariableStatusItemLength)
            button = self.status_item.button()
            if button is not None:
                img = NSImage.imageWithSystemSymbolName_accessibilityDescription_(
                    "wrench.and.screwdriver", "App Mechanic"
                )
                if img is not None:
                    img.setTemplate_(True)
                    button.setImage_(img)
                else:
                    button.setTitle_("🔧")
                button.setToolTip_(f"App Mechanic v{APP_VERSION}")

            menu = NSMenu.alloc().init()
            title_item = NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(
                f"App Mechanic v{APP_VERSION}", None, ""
            )
            title_item.setEnabled_(False)
            menu.addItem_(title_item)
            menu.addItem_(NSMenuItem.separatorItem())

            open_item = NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(
                "Open Dashboard", "openDashboard:", ""
            )
            open_item.setTarget_(self)
            menu.addItem_(open_item)

            quit_item = NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(
                "Quit App Mechanic", "quitApp:", "q"
            )
            quit_item.setTarget_(self)
            menu.addItem_(quit_item)

            self.status_item.setMenu_(menu)

        def applicationShouldHandleReopen_hasVisibleWindows_(self, sender, flag):
            # Re-clicking App Mechanic.app in Finder/Spotlight/Applications while running
            # reopens the browser dashboard cleanly instead of triggering a LaunchServices error.
            open_dashboard(port)
            return False

        @objc.IBAction
        def openDashboard_(self, sender):
            open_dashboard(port)

        @objc.IBAction
        def quitApp_(self, sender):
            request_shutdown("user clicked Menu Bar Quit")

        def applicationShouldTerminate_(self, sender):
            _shutdown_requested.set()
            if _active_httpd is not None:
                try:
                    threading.Thread(target=_active_httpd.shutdown, daemon=True).start()
                except Exception:
                    pass
            return NSTerminateNow

    app = NSApplication.sharedApplication()
    app.setActivationPolicy_(NSApplicationActivationPolicyAccessory)
    delegate = AppMechanicAppDelegate.alloc().init()
    app.setDelegate_(delegate)
    app.run()

def start_server(port=8000):
    global _active_httpd, _app_port
    _app_port = port
    handler = DashboardHTTPRequestHandler

    try:
        httpd = ThreadedTCPServer(("127.0.0.1", port), handler)
    except OSError as e:
        if e.errno == 48:
            print(f"Port {port} is already in use. Opening existing instance...")
            open_dashboard(port)
            sys.exit(0)
        else:
            raise e

    _active_httpd = httpd
    print(f"==========================================")
    print(f"  Dashboard Server Running on port {port}")
    print(f"  Access UI at http://localhost:{port}")
    print(f"  Press Ctrl+C in this Terminal to exit.")
    print(f"==========================================")

    threading.Thread(target=_heartbeat_watchdog, daemon=True).start()
    open_dashboard(port)

    use_cocoa = False
    if sys.platform == "darwin":
        try:
            import AppKit  # noqa: F401
            use_cocoa = True
        except ImportError:
            use_cocoa = False

    if use_cocoa:
        server_thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        server_thread.start()
        try:
            _run_cocoa_app(port=port)
        except KeyboardInterrupt:
            request_shutdown("KeyboardInterrupt")
        finally:
            try:
                httpd.server_close()
            except Exception:
                pass
    else:
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            request_shutdown("KeyboardInterrupt")
        finally:
            try:
                httpd.server_close()
            except Exception:
                pass

def check_single_instance(port=8000):
    """If another instance is already running on the port, open the browser to it and exit."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        # connect_ex returns 0 if connection succeeds (meaning port is actively in use by our app)
        if s.connect_ex(('localhost', port)) == 0:
            print(f"App Mechanic is already running on port {port}. Opening existing instance...")
            subprocess.call(['open', f'http://localhost:{port}'])
            # Delay exit slightly so macOS Finder doesn't show "not open anymore" error
            time.sleep(1.5)
            sys.exit(0)

def main():
    global is_scanning
    print("==========================================")
    print("            App Mechanic                  ")
    print("==========================================")
    
    check_single_instance(port=8000)
    
    # Mark scanning true and launch the initial scan in a background thread so the
    # browser dashboard opens immediately (<1s) with a live "Scanning your Mac..." modal
    # instead of leaving the user with 20-30s of dead air.
    is_scanning = True
    threading.Thread(target=run_scan, daemon=True).start()
    start_server(port=8000)

if __name__ == "__main__":
    main()
