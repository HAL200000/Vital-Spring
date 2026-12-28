"""One image + research question + optional CohortPilot summary."""
import argparse
import base64
import json
import os
from pathlib import Path
import urllib.error
import urllib.request


def interpret(image, question, context="", max_tokens=2048):
    token = os.environ.get("VS_API_KEY", "").strip()
    if not token:
        key_path = Path(os.environ.get("VS_KEY_FILE", Path.home() / ".vital_spring_key"))
        token = key_path.read_text(encoding="utf-8").strip()
    url = os.environ.get("VS_URL", "http://127.0.0.1:18210").rstrip("/")
    data = {
        "image": base64.b64encode(Path(image).read_bytes()).decode("ascii"),
        "question": question,
        "context": context,
        "max_tokens": max_tokens,
    }
    request = urllib.request.Request(
        url + "/v1/interpret",
        data=json.dumps(data, ensure_ascii=False).encode("utf-8"),
        headers={"Authorization": "Bearer " + token, "Content-Type": "application/json"},
    )
    client = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with client.open(request, timeout=360) as response:
            return json.load(response)
    except urllib.error.HTTPError as error:
        detail = error.read(800).decode("utf-8", errors="replace")
        raise RuntimeError(f"HTTP {error.code} {detail}") from error


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("image", nargs="?", default=Path(__file__).with_name("example.png"))
    parser.add_argument("--question", default="图中各组的生存曲线有何差异？请用两句话解读。")
    parser.add_argument("--context", default="队列研究，主要关注分组与生存结局的关联。")
    parser.add_argument("--max-tokens", type=int, default=2048)
    args = parser.parse_args()
    result = interpret(args.image, args.question, args.context, args.max_tokens)
    print(result["answer"])
