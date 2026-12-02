"""Git Data API 推送工具（HTTPS/schannel 被掐断时的 fallback）。

背景：本机 `git push` 经常 `schannel: failed to receive handshake`，
但 api.github.com 正常。红线要求此时走 Git Data API：
blobs -> trees -> commits -> PATCH refs，并以 **REMOTE_TREE == 本地 HEAD^{tree}** 复核。
（commit SHA 必然不同：API 重建的 author/committer 元数据不一样，判据是 tree 相等。）

三个必须遵守的坑（都踩过）：
1. **不能读工作区字节**：工作区是 CRLF、仓库里是 LF，`open(path,'rb')` 上传会让 tree sha
   对不上。必须 `git cat-file blob <local_sha>` 取仓库内原始字节再 base64 上传，
   并断言返回 sha == 本地 sha。
2. **tree.sha 必须是远端已存在的对象**：直接把本地新 blob sha 塞进 tree 会报
   `tree.sha ... is not a valid blob`，必须先 POST /git/blobs。
3. **必须 `-c core.quotepath=false` + `--name-status`**：默认输出把中文路径转义成
   `"docs/\345\270\256..."`（带引号），既让 API 报 `malformed path component`，
   又让 `os.path.exists()` 全判 False 而**误当成删除**。

用法：
    py -3 tools/api_push.py --message-file <path>          # 正常推送
    py -3 tools/api_push.py --message-file <path> --rewind  # 丢弃远端刚推错的 commit 重建
    py -3 tools/api_push.py --message-file <path> --dry     # 只算不推

令牌只从 `git credential fill` 读入内存，绝不打印、绝不写盘。
"""
import argparse
import base64
import json
import os
import subprocess
import sys
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor

OWNER = os.environ.get("QC_PUSH_OWNER", "LiuHao2611")
REPO = os.environ.get("QC_PUSH_REPO", "qq_bridge_official")
BRANCH = os.environ.get("QC_PUSH_BRANCH", "main")
API = "https://api.github.com"


def sh(*args, stdin=None):
    return subprocess.run(args, capture_output=True, text=True, check=True,
                          input=stdin).stdout


def token():
    out = sh("git", "credential", "fill",
             stdin="protocol=https\nhost=github.com\n\n").replace("\r", "")
    for line in out.splitlines():
        if line.startswith("password="):
            return line[len("password="):].strip()
    raise SystemExit("取不到 GitHub 凭据（git credential fill 无 password）")


class Api:
    def __init__(self, tok):
        self._tok = tok

    def __call__(self, method, path, payload=None):
        data = json.dumps(payload).encode() if payload is not None else None
        req = urllib.request.Request(API + path, data=data, method=method)
        req.add_header("Authorization", "Bearer " + self._tok)
        req.add_header("Accept", "application/vnd.github+json")
        req.add_header("X-GitHub-Api-Version", "2022-11-28")
        if data:
            req.add_header("Content-Type", "application/json")
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                return json.loads(r.read().decode())
        except urllib.error.HTTPError as e:
            raise SystemExit("%s %s -> %s %s"
                             % (method, path, e.code, e.read().decode()[:400]))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--message-file", required=True)
    ap.add_argument("--rewind", action="store_true",
                    help="丢弃远端刚推错的 commit，用本地 HEAD~1 作父并 force 更新 ref")
    ap.add_argument("--dry", action="store_true", help="只计算不写入")
    args = ap.parse_args()

    api = Api(token())
    msg = open(args.message_file, encoding="utf-8").read().replace("\r", "")
    head = sh("git", "rev-parse", "HEAD").strip()
    head_tree = sh("git", "rev-parse", "HEAD^{tree}").strip()

    ref = api("GET", "/repos/%s/%s/git/ref/heads/%s" % (OWNER, REPO, BRANCH))
    remote_sha = ref["object"]["sha"]
    print("remote head:", remote_sha)
    if remote_sha == head:
        print("already in sync, nothing to do")
        return

    parent = remote_sha
    if args.rewind:
        parent = sh("git", "rev-parse", "HEAD~1").strip()
        print("rewind parent ->", parent)

    # base_tree：parent 在本地有对象就直接算（更快、无需 API），否则问远端
    if subprocess.run(["git", "cat-file", "-e", parent],
                      capture_output=True).returncode == 0:
        base_tree = sh("git", "rev-parse", parent + "^{tree}").strip()
    else:
        base_tree = api("GET", "/repos/%s/%s/git/commits/%s"
                        % (OWNER, REPO, parent))["tree"]["sha"]
    print("base tree  :", base_tree)

    # diff 基线：parent 本地有对象就用它，否则回退 HEAD~1
    # （远端 commit 由 API 创建，本地通常没有，而每次都是「提交一个、推一个」）
    if subprocess.run(["git", "cat-file", "-e", parent],
                      capture_output=True).returncode == 0:
        diff_base = parent
    else:
        diff_base = sh("git", "rev-parse", "HEAD~1").strip()
        print("parent 本地不存在，diff 基线回退到 HEAD~1:", diff_base)

    # 坑3：quotepath=false + name-status
    raw = sh("git", "-c", "core.quotepath=false", "diff", "--name-status",
             diff_base, head)
    keep, deleted = [], []
    for line in raw.splitlines():
        if not line.strip():
            continue
        parts = line.split("\t")
        status, path = parts[0][:1], parts[-1]
        (deleted if status == "D" else keep).append(path)
    print("changed: %d (blob %d / delete %d)" % (len(keep) + len(deleted),
                                                 len(keep), len(deleted)))

    # 从 HEAD tree 取真实 mode + blob sha（坑1：不读工作区）
    pairs = []
    for p in keep:
        out = sh("git", "ls-tree", "HEAD", "--", p).strip()
        if not out:
            raise SystemExit("ls-tree 取不到: %s" % p)
        meta = out.partition("\t")[0]
        mode, _typ, sha = meta.split()
        pairs.append({"path": p.replace("\\", "/"), "mode": mode, "sha": sha})

    if args.dry:
        print("[dry] 将上传 %d blob、删除 %d，tree 预计 = %s"
              % (len(pairs), len(deleted), "(unchecked)"))
        return

    # 坑2：新 blob 必须先上传到远端
    def upload(local_sha):
        raw_bytes = subprocess.run(["git", "cat-file", "blob", local_sha],
                                   capture_output=True, check=True).stdout
        got = api("POST", "/repos/%s/%s/git/blobs" % (OWNER, REPO),
                  {"content": base64.b64encode(raw_bytes).decode(),
                   "encoding": "base64"})["sha"]
        if got != local_sha:
            raise SystemExit("blob sha 不一致: local=%s remote=%s" % (local_sha, got))
        return local_sha

    with ThreadPoolExecutor(max_workers=8) as ex:
        list(ex.map(upload, [e["sha"] for e in pairs]))

    entries = [{"path": e["path"], "mode": e["mode"], "type": "blob", "sha": e["sha"]}
               for e in pairs]
    for p in deleted:
        entries.append({"path": p.replace("\\", "/"), "mode": "100644",
                        "type": "blob", "sha": None})

    tree = api("POST", "/repos/%s/%s/git/trees" % (OWNER, REPO),
               {"base_tree": base_tree, "tree": entries})
    print("new tree   :", tree["sha"])

    commit = api("POST", "/repos/%s/%s/git/commits" % (OWNER, REPO),
                 {"message": msg, "tree": tree["sha"], "parents": [parent]})
    print("new commit :", commit["sha"])

    api("PATCH", "/repos/%s/%s/git/refs/heads/%s" % (OWNER, REPO, BRANCH),
        {"sha": commit["sha"], "force": bool(args.rewind)})
    print("ref updated->", commit["sha"])

    # 复核：红线判据是 tree 相等（SHA 不同属正常）
    ref2 = api("GET", "/repos/%s/%s/git/ref/heads/%s" % (OWNER, REPO, BRANCH))
    c2 = api("GET", "/repos/%s/%s/git/commits/%s"
             % (OWNER, REPO, ref2["object"]["sha"]))
    print("REMOTE_SHA :", c2["sha"])
    print("REMOTE_TREE:", c2["tree"]["sha"])
    print("LOCAL_TREE :", head_tree)
    ok = c2["tree"]["sha"] == head_tree
    print("TREE_MATCH :", ok)
    if not ok:
        sys.exit(1)


if __name__ == "__main__":
    main()
