"""Fine-tune the final two MiniLM blocks for local-name recall."""
import csv
import json
import random
import re
import shutil
from pathlib import Path

from recall_names import extra_pairs
import gguf
import torch
from torch.nn import functional as F
from transformers import BertConfig, BertModel, BertTokenizerFast

OUT = Path("recall_training/v2")
BASE = Path.home()/".ollama/models/blobs/sha256-797b70c4edf85907fe0a49eb85811256f65fa0f7bf52166b147fd16be2be4662"


def examples():
    seen, pairs = set(), []
    with open("ultimate_plant_data.csv", encoding="utf-8-sig") as f:
        for row in list(csv.reader(f))[1:]:
            name = row[1].split("(")[0].strip()
            alias = re.split(r"[|(,;/]", row[12])[0].split(":")[-1].strip()
            keys = {x.casefold() for x in [alias, *name.split("/")]}
            keys = {x.strip() for x in keys}
            if len(alias) < 3 or not name or keys & seen or keys & {"unknown","no data available",""}:
                continue
            seen.update(keys)
            pairs.append((alias, name))
    random.Random(42).shuffle(pairs)
    return pairs


def load_model():
    reader = gguf.GGUFReader(str(BASE))
    vocab = reader.fields["tokenizer.ggml.tokens"].contents()
    words = [w[1:] if w.startswith("▁") else w if w.startswith("[") else "##"+w for w in vocab]
    path = OUT/"vocab.txt"
    path.write_text("\n".join(words)+"\n")
    tokenizer = BertTokenizerFast(vocab_file=str(path))
    assert tokenizer.encode("the") == [101, 1996, 102]
    model = BertModel(BertConfig(hidden_size=384, num_hidden_layers=6,
        num_attention_heads=12, intermediate_size=1536), add_pooling_layer=False)
    mapping = dict(token_embd="embeddings.word_embeddings", position_embd="embeddings.position_embeddings",
                   token_types="embeddings.token_type_embeddings", token_embd_norm="embeddings.LayerNorm")
    for i in range(6):
        for src, dst in zip("attn_q attn_k attn_v attn_output attn_output_norm ffn_up ffn_down layer_output_norm".split(),
                "attention.self.query attention.self.key attention.self.value attention.output.dense attention.output.LayerNorm intermediate.dense output.dense output.LayerNorm".split()):
            mapping[f"blk.{i}.{src}"] = f"encoder.layer.{i}.{dst}"
    keys = {t.name: mapping[t.name.rsplit(".",1)[0]]+"."+t.name.split(".")[-1] for t in reader.tensors}
    model.load_state_dict({keys[t.name]: torch.tensor(t.data, dtype=torch.float32) for t in reader.tensors})
    model.requires_grad_(False)
    model.encoder.layer[-2:].requires_grad_(True)
    return model, tokenizer, keys


def main():
    OUT.mkdir(exist_ok=True, parents=True)
    torch.manual_seed(42)
    torch.set_num_threads(4)
    model, tokenizer, keys = load_model()
    pairs = examples()
    test, dev, train = pairs[:120], pairs[120:220], pairs[220:]
    extra, fresh = extra_pairs(pairs)
    train.extend(extra)
    print("extra/fresh",len(extra),len(fresh))
    print("train/dev/test",len(train),len(dev),len(test))
    optimizer = torch.optim.AdamW(filter(lambda p:p.requires_grad, model.parameters()), lr=5e-5)

    def scores(batch, query, memory):
        texts = [query.format(a) for a,n in batch]+[memory.format(n) for a,n in batch]
        inputs = tokenizer(texts, padding=True, return_tensors="pt")
        hidden = model(**inputs).last_hidden_state
        pooled = (hidden * inputs.attention_mask.unsqueeze(-1)).sum(1)
        a,b = F.normalize(pooled).chunk(2)
        return a @ b.T

    @torch.no_grad()
    def evaluate(batch):
        model.eval()
        sim = scores(batch, "What did we discuss about {}?", "I am growing {} in my garden.")
        ranks = (sim >= sim.diag()[:,None]).sum(1)
        return dict(top1=(ranks==1).sum().item(), top5=(ranks<=5).sum().item(), mrr=ranks.float().reciprocal().mean().item())

    baseline = evaluate(test)
    scientific_base = evaluate(fresh)
    best = evaluate(dev)["mrr"]
    print("baseline",baseline,best)
    rng = random.Random(42)
    checkpoint = None
    for epoch in range(6):
        rng.shuffle(train)
        if epoch % 2:
            train.sort(key=lambda pair: pair[1].casefold().split()[-1])
        model.train()
        for i in range(0,len(train),32):
            batch = train[i:i+32]
            sim = scores(batch, rng.choice(["How do I water {}?", "Tell me about {}", "{}"]),
                         rng.choice(["I planted {} last year.", "My {} needs care.", "{}"]))
            labels = torch.arange(len(batch))
            loss = (F.cross_entropy(sim*14,labels)+F.cross_entropy(sim.T*14,labels))/2
            optimizer.zero_grad()
            loss.backward()
            optimizer.step()
        metrics = evaluate(dev)
        print(epoch+1,metrics)
        if metrics["mrr"] > best:
            best = metrics["mrr"]
            checkpoint = {k:p.detach().clone() for k,p in model.named_parameters() if p.requires_grad}
    if checkpoint is None:
        raise RuntimeError("No validation improvement")
    target = OUT/"hirvagaar.gguf"
    shutil.copyfile(BASE,target)
    output = gguf.GGUFReader(str(target),"r+")
    for tensor in output.tensors:
        key = keys[tensor.name]
        if key in checkpoint:
            tensor.data[:] = checkpoint[key].numpy()
            checkpoint[key] = torch.tensor(tensor.data,dtype=torch.float32)
    output.data.flush()
    model.load_state_dict(checkpoint,strict=False)
    report = dict(train=len(train),validation=len(dev),test=len(test),baseline=baseline,tuned=evaluate(test))
    report.update(scientific_base=scientific_base, scientific_tuned=evaluate(fresh))
    print(report)
    (OUT/"metrics.json").write_text(json.dumps(report,indent=2))
    (OUT/"Modelfile").write_text("FROM ./hirvagaar.gguf\n")


if __name__ == "__main__":
    main()
