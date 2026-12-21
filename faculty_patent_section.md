# Faculty Review Draft: Memory Architecture Evaluation

## 5.1 Controlled evaluation

The base model was not fine-tuned. Inference used the locally installed **Qwen3 8B (Q4_K_M quantization)**. The evaluation ran through a controlled benchmark harness, not through the project's web UI endpoint. It used a 109-turn synthetic environmental session, 12 multi-hop probes per configuration, and 5,418 source rows from the project's CSV, SQLite, and workbook files. Duplicate records present in multiple sources were retained.

The Hot layer retained the six most recent raw turns. The Warm layer represented older turns as key-value states. The Cold layer supplied botanical records through a token-to-record index. The results below are measurements from this harness and should not be described as full web-application results.

| Configuration | Mean Qwen input tokens/query | End-to-end query latency | Episodic fact retention | Cold record recall@5 | Python pipeline peak RSS | Ollama runner peak RSS |
|---|---:|---:|---:|---:|---:|---:|
| Experiment 1: Flat context | 2,050 | 3,210 ms | 8.3% (4/48 facts) | Not applicable | 73.7 MB | 6,673 MB |
| Experiment 2: Hot + Warm; full Cold scan | 235.7 (**88.5% reduction**) | 2,018 ms | 97.9% (47/48 facts) | Not applicable | 63.3 MB | 7,126 MB |
| Experiment 3: Hot + Warm + indexed Cold | 235.7 (**88.5% reduction**) | 1,805 ms | 97.9% (47/48 facts) | 100% (12/12 probes) | 67.3 MB | 7,126 MB |

The mean input-token count fell by 88.5% in Experiments 2 and 3 compared with the flat baseline. End-to-end latency also fell. Comparing Experiments 2 and 3, the Cold index reduced mean latency by approximately 10.5%; prompt-token counts were the same because both configurations supplied the same compact botanical record to the model.

Episodic retention counts the four requested event fields per probe. Across all six requested fields (four event fields plus scientific name and family), 11 of 12 responses were fully exact (91.7%) in Experiments 2 and 3. This is a controlled, small-sample result, not a general accuracy guarantee.

### Experiment 4: Compression interval

| Compression interval | Mean Qwen input tokens/query | Episodic fact retention | All six fields exact | End-to-end latency |
|---:|---:|---:|---:|---:|
| Every 3 turns | 235.7 | 97.9% | 91.7% | 1,799 ms |
| Every 5 turns | 242.7 | 97.9% | 91.7% | 1,842 ms |
| Every 10 turns | 250.4 | 97.9% | 91.7% | 2,075 ms |

Among the tested intervals, compression every 3 turns had the lowest measured token count and latency at the same measured retention. Cold-tier pruning was not varied in this experiment.

### RAM interpretation

The sampled Python pipeline peak was 63–74 MB. The Ollama runner, which contains the model and runtime context, peaked at approximately 6.7–7.1 GB. Combined sampled RSS therefore did **not** decrease: it was 6,747 MB in Experiment 1 and 7,189–7,193 MB in Experiments 2–3. This run supports a reduction in prompt tokens and latency; it does not support a claim of lower total system RAM. The model runner stayed resident between arms, so its peak RSS is reported separately from the pipeline process.

### Warm-state example

The following illustrates the fields used by the current Warm-state compressor; it is an example, not a measured turn from the benchmark:

```json
{
  "turn": 42,
  "species_or_topic": ["mangifera", "indica"],
  "stress_or_condition": ["yellowing"],
  "prior_action": ["watered"],
  "question_summary": "Mango leaves showed yellowing after dry soil.",
  "answer_summary": "Check soil moisture and water if the root zone is dry."
}
```

### Figure 1

Figure 1 shows the proposed flow: a query router selects relevant Hot, Warm, and Cold context; a prompt builder supplies that context to the frozen model; and a post-turn compressor moves older raw turns into structured Warm states.

![Figure 1. Three-tier hierarchical memory architecture](fig1_hierarchical_memory.svg)

### Scope and implementation limits

- The long-horizon benchmark uses a custom harness. It does not call the project's web UI endpoint.
- The harness indexes all local CSV, SQLite, and workbook rows. The current application Cold-store initializer loads `ultimate_plant_data.csv` only; the application has not yet been shown to use the full 5,418-row corpus.
- The harness uses an in-memory token-to-record index. The application uses SQLite. These are different retrieval implementations.
- Retrieval used structured plant-name probes. Misspellings, vague symptom descriptions, and synonym routing were not evaluated; fuzzy-match and synonym fallbacks remain future work.
- Compression interval was varied, but Cold-tier pruning was not.
- The installed model is Qwen3 8B Q4_K_M. These results are not for an 8-bit quantization.

## 5.2 Drawings, block diagrams, and technical details

The invention described here is a computer-implemented plant-information assistant that combines a user interface, an application server, a local inference worker, and persistent Hot/Warm/Cold memory. The drawings describe the software system and its operating method; no biomedical device, hair-care formulation, or physical assembly is part of this invention. Figure 1 shows the memory tiers and retrieval path. Figure 2 shows the application components and their connections. Figure 3 shows the per-query and post-query method. The reference numerals below are consistent across the drawings and this description.

### FIG. 1 — Hierarchical memory and retrieval architecture

Figure 1 illustrates a query (110) entering a memory controller (120). The controller obtains recent raw turns from Hot memory (130), compressed older-turn states from Warm memory (140), and matching plant records from the indexed Cold store (150). A prompt composer (160) combines the selected context and sends it to a frozen language model (170). Following a response, a turn writer (180) stores the interaction and promotes turns beyond the Hot window into structured Warm states on the configured compression cadence. See [Figure 1](fig1_hierarchical_memory.svg).

### FIG. 2 — Application system block diagram

Figure 2 shows a browser interface (210) communicating with a web application server (220). The server routes assistant requests to a local AI worker (230). The worker reads and updates a persistent SQLite memory database (240), which contains session turns, compressed states, and indexed plant records and enrichment fields. The worker sends a prompt to a locally hosted language model runtime (250) and returns the response through the web server to the browser. The language model remains frozen during inference; the memory database changes as sessions progress. See [Figure 2](fig2_system_block_diagram.svg).

### FIG. 3 — Method of providing a context-aware response

Figure 3 illustrates a method (300): receive a query and session identifier (310); retrieve the latest raw turns and relevant compressed states (320); retrieve ranked botanical records from the Cold index (330); compose a bounded prompt (340); obtain a response from the frozen model (350); return the response (360); save the turn and compress eligible older turns into Warm memory (370). The query path uses indexed record lookup rather than placing the full botanical corpus into the prompt. See [Figure 3](fig3_method_flow.svg).

### System component table

| Reference numeral / component | Function in the system | Placement / technical details |
|---|---|---|
| 100 — Plant-information assistant system | Coordinates query handling, memory retrieval, inference, and response delivery | Runs on a local computer; web interface and local model services communicate over loopback or the local application connection |
| 110 — User query | Carries the user's plant question and session identifier | Entered through the AI Plant Search page and sent to the application server |
| 120 — Memory controller | Selects the relevant memory tiers and controls reads and writes | Implemented in the Python AI worker using `memory_store.py` |
| 130 — Hot memory | Retains the latest six raw question/answer turns | `hot_turns` table in SQLite; raw content is available for immediate conversational context |
| 140 — Warm memory | Retains compact key-value summaries for older turns | `warm_states` table in SQLite; fields include topic, condition, action, and short question/answer summaries; current compression cadence is every three turns |
| 150 — Cold botanical store | Supplies relevant botanical records and enrichment metadata | SQLite tables `cold_records`, `cold_terms`, and `plant_enrichment`, indexed by token, name, category, and group; initialized from local CSV data |
| 160 — Prompt composer | Combines the query, session context, and retrieved records into model input | Runs in the AI worker; only selected records and memory are added to the prompt |
| 170 — Language model runtime | Generates a natural-language answer from the bounded prompt | Local Ollama runtime using frozen Qwen 3 8B Q4_K_M; no fine-tuning is performed in the evaluated configuration |
| 180 — Turn writer/compressor | Persists a new interaction and converts eligible older raw turns into structured Warm states | Runs after inference and updates the SQLite session tables transactionally |
| 210 — Browser interface | Captures user input and displays answers and matched plant details | AI Plant Search page in the web application |
| 220 — Web application server | Serves pages and proxies AI requests | Express server; starts and stops the local AI worker and an Ollama process when it owns that process |
| 230 — Local AI worker | Executes retrieval, prompt assembly, inference calls, and memory writes | Python HTTP service bound to loopback port 8081 by the application configuration |
| 240 — Persistent memory database | Stores session and botanical-memory records across requests and restarts | SQLite database configured by `HIRVAGAAR_MEMORY_DB` |
| 250 — Model runtime | Hosts the frozen language model and exposes local inference API | Ollama API on loopback; Qwen model is warmed at application startup and retained for a configured interval |

### Operating sequence and configuration table

| Stage | Operation | Example implementation detail |
|---|---|---|
| S310 — Receive | Accept a text query and session identifier | Validate query and session token before retrieval |
| S320 — Read episodic memory | Load up to six recent raw turns and up to twelve recent Warm states | Session-scoped SQL queries; Warm states are returned in chronological order |
| S330 — Retrieve botanical records | Tokenize the query and rank records by matching indexed terms | SQLite joins indexed `cold_terms` to `cold_records`; limit is configurable in the worker (currently 50 for answer context) |
| S340 — Compose prompt | Add assistant rules, question, Hot/Warm context, and selected botanical records | JSON serialization preserves non-ASCII plant names; full CSV corpus is not copied into each prompt |
| S350 — Infer | Send prompt to the local model runtime | Temperature 0.2; model weights are not updated |
| S360 — Return | Send generated answer and any matched plant card to the web client | Express proxies the worker response to the AI Plant Search page |
| S370 — Persist and compress | Save the interaction; compress eligible turns older than the six-turn Hot window on a three-turn cadence | Structured state stores topic, condition, action, and bounded summaries |

The application Cold store currently indexes `ultimate_plant_data.csv` and joins locally stored enrichment data. The larger multi-source, 5,418-row corpus and the 109-turn results in Section 5.1 belong to the separate controlled benchmark harness; they are not asserted to be the live application's indexed corpus. Wikimedia URLs and attribution are pre-populated in the local enrichment file, avoiding a live Wikimedia request during normal record retrieval.

### Model training and formulation details

No model training or fine-tuning was performed for the evaluated memory architecture. Qwen 3 8B Q4_K_M is frozen and called for inference; the system's persistent state resides in the external SQLite memory store. FloraSense is a separate image-classification model used by the photo-identification feature and is also loaded for inference only. It does not train on the project's image folders at runtime. Because the invention is a software system, the physical-component formulation and device-assembly examples in the supplied template do not apply. No tried-and-optimized chemical formulation, percentage range, or manufacturing process is claimed in this section.

## 5.3 Testing and trials information of the invention

### Test objective and protocol

The trials evaluated whether persistent tiered memory and indexed botanical retrieval could reduce the prompt burden while preserving conversational facts and botanical details. Testing used a controlled benchmark harness, not the live web application. The harness ran on an Apple M4 computer with 16 GB unified memory using a frozen Qwen 3 8B model quantized as Q4_K_M and a 4,096-token context window. A synthetic environmental session contained 109 turns. Twelve multi-hop probes per configuration asked for details from two separated events and the scientific name and family of a plant. Thus, 48 episodic fields (four per probe) and botanical record retrieval were measured. The source pool contained 5,418 rows drawn from local CSV, SQLite, and workbook sources, including duplicated records across sources.

The principal measurements were actual Qwen input tokens per query, end-to-end query latency, episodic fact retention, exact botanical name/family accuracy, Cold-record recall at five, and sampled process memory. The results are descriptive for this small controlled protocol; no confidence interval or broad population accuracy estimate was established.

### Alternative system trials

| Trial | Context and retrieval configuration | Mean input tokens/query | Mean end-to-end latency | Episodic fields exact | Botanical record recall@5 | Observation |
|---|---|---:|---:|---:|---:|---|
| 1 — Flat-context baseline | Full raw session context; no Hot/Warm compression; no indexed Cold retrieval | 2,050 | 3,210.1 ms | 4/48 (8.3%) | Not separately applicable | Baseline performed poorly on distant-event recall and exact botanical answers under the fixed context window. |
| 2 — Tiered memory with scan | Six-turn Hot window and compressed Warm states; full-corpus Cold scan selects a record | 235.7 | 2,018.1 ms | 47/48 (97.9%) | Not separately reported | Reduced input tokens by 88.5% against Trial 1 while substantially improving episodic retention. |
| 3 — Tiered memory with index | Same Hot/Warm prompt organization; Cold records selected with a token-to-record index | 235.7 | 1,805.4 ms | 47/48 (97.9%) | 12/12 (100%) | Matching indexed retrieval retained the compact prompt and reduced measured latency by about 10.5% relative to Trial 2. |

For Trials 2 and 3, exact scientific-name accuracy and family accuracy were each 100% over the 12 probes. All six requested fields were fully exact in 11 of 12 responses (91.7%). Trial 3's Cold recall-at-five was 12 of 12. The benchmark therefore exceeded 50% on the measured retention and retrieval objectives in the tiered-memory alternatives, while the flat baseline's 8.3% episodic retention is retained here as an unfavorable comparison rather than omitted.

### Compression-cadence trials

The Hot window was held at six turns while the Warm compression interval was varied. All three cadence trials yielded 97.9% episodic-field retention and 91.7% fully exact six-field responses.

| Trial | Compression interval | Mean input tokens/query | Mean latency | Episodic retention | All six fields exact |
|---|---:|---:|---:|---:|---:|
| 4A | Every 3 turns | 235.7 | 1,799.0 ms | 97.9% | 91.7% |
| 4B | Every 5 turns | 242.7 | 1,842.1 ms | 97.9% | 91.7% |
| 4C | Every 10 turns | 250.4 | 2,074.7 ms | 97.9% | 91.7% |

Among the tested alternatives, three-turn compression produced the lowest measured token count and latency at equal measured retention. This result informed the current three-turn compression cadence. Cold-tier pruning and alternative compression content were not varied in this cadence sweep.

### Memory, interpretation, and limitations

The Python pipeline's sampled peak RSS was 63.3–73.7 MB across the principal configurations. The Ollama runner's sampled peak RSS was approximately 6.7–7.1 GB. Combined sampled RSS was approximately 6.75 GB for Trial 1 and 7.19 GB for Trials 2 and 3. Accordingly, the tests support lower prompt-token count and latency, but do not demonstrate lower total system memory use. The runner remained resident between arms, and the reported runner peaks are not isolated memory deltas.

The trials do not establish live web-application latency, general botanical-answer accuracy, robust retrieval for misspellings or vague symptom wording, or performance over arbitrary user sessions. In particular, the harness used an in-memory Cold index over the multi-source corpus, whereas the application uses a SQLite metadata index initialized from `ultimate_plant_data.csv` and enrichment data. The FloraSense photo classifier and photo-upload flow were not part of these trials; no classification accuracy for that feature is claimed here. Additional end-to-end application testing and image-classifier validation on held-out dataset images are required before making those performance claims.
