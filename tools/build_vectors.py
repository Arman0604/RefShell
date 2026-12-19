"""Build the bundled static English word vectors offline from MiniLM (build-only PyTorch).

Use sentence-transformers/all-MiniLM-L6-v2 revision
1110a243fdf4706b3f48f1d95db1a4f5529b4d41. Pass its local snapshot folder.
"""

import base64
import hashlib
import json
import re
import sys
from pathlib import Path

import torch
from torch.nn import functional as F


def verified(path, digest):
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != digest:
        raise ValueError(f"Unexpected MiniLM input {path.name}")
    return data


def weights(folder):
    raw = verified(
        folder / "model.safetensors",
        "53aa51172d142c89d9012cce15ae4d6cc0ca6895895114379cacb4fab128d9db",
    )
    start = 8 + int.from_bytes(raw[:8], "little")
    tensors = {}
    for name, spec in json.loads(raw[8:start]).items():
        if spec.get("dtype") == "F32":
            a, b = spec["data_offsets"]
            data = bytearray(raw[start + a : start + b])
            tensors[name] = torch.frombuffer(data, dtype=torch.float32).view(spec["shape"])
    return tensors


def encode(w, ids):
    """MiniLM encoder on [CLS] word [SEP], so no padding mask is required."""

    def norm(x, prefix):
        return F.layer_norm(x, (384,), w[prefix + ".weight"], w[prefix + ".bias"], 1e-12)

    def dense(x, key):
        return F.linear(x, w[layer + key + ".weight"], w[layer + key + ".bias"])

    x = w["embeddings.word_embeddings.weight"][ids]
    x += w["embeddings.position_embeddings.weight"][:3]
    x += w["embeddings.token_type_embeddings.weight"][0]
    x = norm(x, "embeddings.LayerNorm")
    for i in range(6):
        layer = f"encoder.layer.{i}."
        q, k, v = (
            dense(x, "attention.self." + key).view(-1, 3, 12, 32).transpose(1, 2)
            for key in ("query", "key", "value")
        )
        heads = F.scaled_dot_product_attention(q, k, v).transpose(1, 2).reshape(-1, 3, 384)
        x = norm(x + dense(heads, "attention.output.dense"), layer + "attention.output.LayerNorm")
        hidden = F.gelu(dense(x, "intermediate.dense"))
        x = norm(x + dense(hidden, "output.dense"), layer + "output.LayerNorm")
    return F.normalize(x.mean(dim=1))


@torch.inference_mode()
def build(folder):
    vocab = (
        verified(
            folder / "vocab.txt", "07eced375cec144d27c900241f3e339478dec958f92fddbc551f295c992038a3"
        )
        .decode()
        .splitlines()
    )
    words = {word: i for i, word in enumerate(vocab) if re.fullmatch("[a-z]{2,}", word)}
    w = weights(folder)
    ids = torch.tensor([[vocab.index("[CLS]"), i, vocab.index("[SEP]")] for i in words.values()])
    vectors = torch.cat([encode(w, batch) for batch in ids.split(512)])
    vectors -= vectors.mean(dim=0)
    _, axes = torch.linalg.eigh(vectors.T @ vectors)
    projected = F.normalize(vectors @ axes[:, -96:])
    quantized = (projected * 127).round().to(torch.int8)
    target = Path(__file__).resolve().parents[1] / "src/refshell/interactive/english.vec"
    with target.open("w", encoding="ascii", newline="\n") as output:
        for word, row in zip(words, quantized.numpy(), strict=True):
            output.write(word + " " + base64.b64encode(row.tobytes()).decode() + "\n")
    print(len(words), "vectors,", target.stat().st_size, "bytes")


if __name__ == "__main__":
    torch.set_num_threads(4)
    build(Path(sys.argv[1]))
