"""三处一致性检查：本地/Gitee 主仓、GitHub 镜像、Zenodo 归档。

用法:
    python check_consistency.py --repo-dir . --gitee yin-kang83/cn-us-ai-compare \\
        --github yin-kang83/cn-us-ai-compare --zenodo-id 24353870

检查项:
1. 本地 HEAD 与 Gitee main 的 commit（克隆后比较）与 tree hash；
2. GitHub main 的 tree hash 与本地一致（内容一致，历史可不同）；
3. Zenodo 记录版本号与发布包 sha256 是否与本地 tag 归档一致；
4. 输出 PASS/FAIL 表。
"""
import argparse
import hashlib
import json
import subprocess
import tempfile
import urllib.request
from pathlib import Path

GIT = r"D:\tools\git\cmd\git.exe"


def run(cmd, cwd=None):
    p = subprocess.run(cmd, check=False, cwd=cwd, capture_output=True, text=True)
    return p.returncode, p.stdout.strip(), p.stderr.strip()


def github_get(url: str, token: str):
    req = urllib.request.Request(url, headers={
        "Authorization": f"token {token}",
        "Accept": "application/vnd.github+json",
        "User-Agent": "cn-us-ai-compare-consistency",
    })
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read().decode())


def zenodo_get(url: str, token: str):
    headers = {
        "Accept": "application/json",
        "User-Agent": "cn-us-ai-compare-consistency",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read().decode())


class TokenNotConfigured(RuntimeError):
    """令牌未配置或读不到；错误信息自带配置方法。"""


def _token_from_file(path: Path) -> str:
    """从指定文件读 token；读不到时抛带说明的错误，不抛裸异常。"""
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError as e:
        raise TokenNotConfigured(
            f"Zenodo token 文件不存在：{path}"
            "（用环境变量 ZENODO_TOKEN_FILE 指定路径，或直接设 ZENODO_TOKEN）") from e
    except UnicodeDecodeError as e:
        raise TokenNotConfigured(f"Zenodo token 文件不是 UTF-8 文本：{path}") from e
    except OSError as e:
        raise TokenNotConfigured(f"Zenodo token 文件读不了：{path}（{e}）") from e
    token = text.strip()
    if not token:
        raise TokenNotConfigured(f"Zenodo token 文件是空的：{path}")
    return token


def zenodo_token() -> str:
    """读取 Zenodo token（不打印）。

    配置方式（按优先级）：
      1. 环境变量 ZENODO_TOKEN：直接放 token；
      2. 环境变量 ZENODO_TOKEN_FILE：放 token 的文件路径（路径由使用者自己定）。

    不再内置任何特定机器的绝对路径。都没配时返回空串（Zenodo 公开记录可匿名读）；
    配了却读不到时抛 TokenNotConfigured，并说明该怎么配。
    """
    import os
    tok = os.environ.get("ZENODO_TOKEN", "").strip()
    if tok:
        return tok
    raw = os.environ.get("ZENODO_TOKEN_FILE", "").strip()
    if raw:
        return _token_from_file(Path(raw).expanduser())
    return ""


def gitee_commit_verdict(local_commit: str, gitee_commit: str) -> str:
    """Gitee main 与本地 HEAD 的 commit 比较结论。

    这里真的做比较：一致给 MATCH，不一致给 DIFF 并带上本地 commit。
    此前这一行的结论被写死成 OK，等于谎报「三处一致」——承诺的 commit 比较从未执行。
    """
    if not gitee_commit:
        return "未校验：无法访问 Gitee"
    if gitee_commit == local_commit:
        return "MATCH"
    return f"DIFF (本地 {local_commit[:12]})"


def github_token() -> str:
    """从环境变量或 git 凭据读取 GitHub token（不打印）。"""
    import os
    tok = os.environ.get("GITHUB_TOKEN", "").strip()
    if tok:
        return tok
    psi = subprocess.run([GIT, "credential", "fill"], check=False,
                         input="protocol=https\nhost=github.com\n\n",
                         capture_output=True, text=True)
    for line in psi.stdout.splitlines():
        if line.startswith("password="):
            return line.split("=", 1)[1]
    return ""


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo-dir", default=".")
    ap.add_argument("--gitee", required=True, help="owner/repo")
    ap.add_argument("--github", required=True, help="owner/repo")
    ap.add_argument("--zenodo-id", required=True, help="Zenodo record id（版本记录）")
    ap.add_argument("--tag", default="v1.3.1")
    ap.add_argument("--release-file", default="",
                    help="Zenodo 上传时使用的 zip 路径（用于精确比对文件校验和）")
    args = ap.parse_args()
    repo = Path(args.repo_dir).resolve()
    results = []

    # 本地
    rc, local_main, _ = run([GIT, "rev-parse", "HEAD"], cwd=repo)
    rc, local_tree, _ = run([GIT, "rev-parse", "HEAD^{tree}"], cwd=repo)
    results.append(("本地 HEAD", local_main[:12], "OK" if rc == 0 else "FAIL"))

    # Gitee
    gitee_url = f"https://gitee.com/{args.gitee}.git"
    with tempfile.TemporaryDirectory() as td:
        rc, _, err = run([GIT, "clone", "--quiet", "--depth", "1", "--branch", "main", gitee_url, td])
        if rc == 0:
            _, g_main, _ = run([GIT, "rev-parse", "HEAD"], cwd=td)
            _, g_tree, _ = run([GIT, "rev-parse", "HEAD^{tree}"], cwd=td)
            # 真的比 commit：本地 HEAD 与 Gitee main 不一致就如实报差异
            results.append(("Gitee main", g_main[:12],
                            gitee_commit_verdict(local_main, g_main)))
            results.append(("Gitee tree", g_tree[:12], "MATCH" if g_tree == local_tree else "DIFF"))
        else:
            results.append(("Gitee main", "N/A", f"未校验：无法访问 Gitee（{err[:60]}）"))
            results.append(("Gitee tree", "N/A", "未校验：无法访问 Gitee"))
            g_tree = ""

    # GitHub（API：ref → commit → tree 比较内容）
    gh_tok = github_token()
    try:
        ref = github_get(f"https://api.github.com/repos/{args.github}/git/ref/heads/main", gh_tok)
        commit_obj = github_get(
            f"https://api.github.com/repos/{args.github}/git/commits/{ref['object']['sha']}", gh_tok)
        gh_tree = commit_obj["tree"]["sha"]
        results.append(("GitHub tree", gh_tree[:12], "MATCH" if gh_tree == local_tree else "DIFF"))
    except Exception as e:  # noqa: BLE001
        results.append(("GitHub tree", "N/A", f"FAIL {str(e)[:60]}"))

    # Zenodo
    try:
        z_tok = zenodo_token()
        rec = zenodo_get(f"https://zenodo.org/api/records/{args.zenodo_id}", z_tok)
        ver = rec.get("metadata", {}).get("version", "")
        doi = rec.get("doi", "")
        files = rec.get("files", [])
        checksum = files[0].get("checksum", "") if files else ""
        algo, _, pub_hash = checksum.partition(":") if ":" in checksum else ("md5", "", checksum)
        results.append(("Zenodo version", ver, "OK" if ver == args.tag else f"DIFF (期望 {args.tag})"))
        results.append(("Zenodo DOI", doi, "OK"))
        # 本地发布包 -> 按 Zenodo 给出的算法比对
        src = Path(args.release_file) if args.release_file else None
        if src is None or not src.exists():
            with tempfile.TemporaryDirectory() as td:
                zpath = Path(td) / "archive.zip"
                rc, _, err = run([GIT, "archive", "--format=zip", f"-o{zpath}", args.tag], cwd=repo)
                if rc != 0:
                    zpath = None
                src = zpath
        if src and src.exists():
            local_hash = hashlib.new(algo, src.read_bytes()).hexdigest() if algo else ""
            results.append((f"Zenodo 文件 {algo}", pub_hash[:16] + "…",
                            "MATCH" if pub_hash == local_hash else f"DIFF (本地 {local_hash[:16]}…)"))
        else:
            results.append(("Zenodo 文件", "N/A", "FAIL 无本地发布包"))
    except TokenNotConfigured as e:
        results.append(("Zenodo", "N/A", f"FAIL {e}"))
    except Exception as e:  # noqa: BLE001
        results.append(("Zenodo", "N/A", f"FAIL {str(e)[:60]}"))

    print("\n=== 三处一致性检查 ===")
    ok = True
    for name, value, verdict in results:
        if verdict not in ("OK", "MATCH"):
            ok = False
        print(f"{name:22s} {value:16s} {verdict}")
    print("=>", "PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
