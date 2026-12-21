"""Compare the two local Ollama encoders on held-out catalog pairs."""
import json
import sys
from pathlib import Path

import numpy as np
from conversation_memory import LocalEncoder
from tune_recall import examples, extra_pairs


def main():
    original = examples()
    _, fresh = extra_pairs(original)
    report = {"local_names": compare(original[:120]), "scientific_names": compare(fresh)}
    if len(sys.argv) == 1:
        Path("recall_training/v2/ollama_metrics.json").write_text(json.dumps(report, indent=2))


def compare(pairs):
    results = []
    print("candidate count",len(pairs))
    texts = [f"What did we discuss about {a}?" for a,n in pairs]
    texts += [f"I am growing {n} in my garden." for a,n in pairs]
    models = sys.argv[1:] or ["hirvagaar-minilm:v1", "hirvagaar-minilm:v2"]
    for model, catalog in [(m,c) for m in models for c in (False, True)]:
        print(model,"catalog",catalog,flush=True)
        encoder = LocalEncoder()
        encoder.name = model
        encoder.use_catalog = catalog
        vectors = []
        for i in range(0, len(texts), 24):
            batch = encoder(texts[i:i+24])
            if not batch:
                raise RuntimeError(f"Failed to embed with {model}")
            vectors.extend(batch)
        queries, records = np.split(np.array(vectors), 2)
        scores = np.einsum("ik,jk->ij", queries, records)
        assert np.isfinite(scores).all() and np.abs(scores).max() <= 1.00001
        ranks = (scores >= scores.diagonal()[:,None]).sum(axis=1)
        results.append(dict(model=model, catalog=catalog, count=len(pairs),
                            top1=int(sum(ranks==1)), top5=int(sum(ranks<=5)),
                            mrr=float(np.mean(1/ranks))))
        print("sample misses", [pairs[i] for i in np.where(ranks>1)[0][:3]])
        print(model, "top1", sum(ranks==1), "top5", sum(ranks<=5), "MRR", np.mean(1/ranks))
    return results


if __name__ == "__main__":
    main()
