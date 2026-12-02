# VN Traffic Law Graph RAG

[![CI](https://github.com/dothanhtruc/vn-traffic-law-graphrag/actions/workflows/ci.yml/badge.svg)](https://github.com/dothanhtruc/vn-traffic-law-graphrag/actions/workflows/ci.yml)

A question-answering system for Vietnamese road traffic law, built on **Graph RAG**. Every claim in an
answer cites the exact Article / Clause / Point, and answers are given **as of a date**: the law has
been amended many times since 2024, so the same question can have different correct answers on
different days.

> **Tóm tắt (VI):** Hệ thống hỏi đáp Luật Giao thông đường bộ Việt Nam dựa trên Graph RAG — trích dẫn
> tới Điều/Khoản/Điểm, xét hiệu lực điều khoản theo ngày áp dụng (kể cả sau các lần sửa đổi), con số
> pháp lý (mức phạt, điểm trừ) lấy từ đồ thị và được kiểm tra lại sau khi sinh. Dự án cá nhân.

![Answer to a multi-step question: every point carries a clickable citation to the exact clause](docs/images/demo_answer.png)

## Why it is hard

- **Law changes over time.** 33 legal documents (laws, decrees, circulars), many amended in 2025–2026.
  A document can be in force while some of its clauses were amended, repealed, or take effect later.
- **Answers must be traceable.** A plausible answer without the right citation is useless for law.
- **Numbers must be exact.** Fines, licence points and suspension periods cannot be left to an LLM.

## Highlights

- **Clause-level temporal versioning.** Amendment instructions ("amend clause 3 Article 6 as
  follows…", "repeal…", "replace the phrase…") are parsed by rules and applied to produce a version
  history for every clause. Checked against the official consolidated texts: **99.75 %, 100 % and
  95.1 %** of clauses match for the three documents that have one.
- **Legal knowledge graph: 23,902 nodes / 43,320 edges.** Structure, amendments and cross-references
  are extracted by rules (no LLM); entities (violations, sanctions, licence points, vehicles, actors,
  definitions) by a self-hosted LLM with a closed catalogue and post-checks. Extraction F1 on a
  reviewed gold set: **0.87 entities / 0.91 relations**. Runs on NetworkX or Neo4j behind one
  interface (100 % query parity).
- **Hybrid retrieval.** BM25 + dense vectors (FAISS) fused with RRF, graph expansion over
  cross-reference / sanction edges, cross-encoder reranking, and a validity filter that only keeps
  clause versions in force on the requested date.
- **Fine-tuned embedding and reranker on a single 24 GB GPU.** Self-written training loop with
  GradCache, mined hard negatives, checkpoint/resume to the Hugging Face Hub. Validation Recall@5:
  embedding 86.5 → **93.9**, reranker 92.8 → **94.9**.
- **The LLM never writes legal numbers.** The prompt gives a numbered table of fines/points taken
  from graph nodes; the model writes placeholders, and a verifier rejects any free-standing number
  and any citation that does not resolve to a clause in force.
- **Everything self-hosted and reproducible.** All models (generator, judge, data annotators,
  embedding, reranker) run on vLLM / PyTorch on a rented RTX 3090 driven over SSH. Pinned model
  revisions, resumable jobs, cached LLM calls, and run artifacts published as GitHub Releases with
  sha256 manifests.

## Architecture

```mermaid
flowchart LR
  subgraph Offline
    A[33 legal documents] --> B[Parse structure<br/>Article / Clause / Point]
    B --> C[Apply amendments<br/>clause versions]
    C --> D[Rule-based references<br/>+ LLM entity extraction]
    D --> E[(Knowledge graph)]
    C --> F[(BM25 + FAISS index)]
  end
  subgraph Online
    Q[Question + date] --> R[Analyze question]
    R --> S[Hybrid retrieval<br/>BM25 + dense + RRF]
    S --> T[Graph expansion]
    T --> U[Rerank + validity filter]
    U --> V[LLM answer<br/>JSON with source / number ids]
    V --> W[Verify numbers + citations]
  end
  E --> T
  F --> S
  E --> W
```

## Demo

Gradio app, started on demand on the rented GPU and viewed through an SSH tunnel
([`docs/m15_demo.md`](docs/m15_demo.md)). Example question: *"My driving licence has lost all its
points — what do I have to do to drive again, and who runs the test?"*

| | |
| --- | --- |
| **Question and "apply as of date".** An empty date means the date mentioned in the question, otherwise today. Sample questions cover each question type. | ![Question form](docs/images/demo_question.png) |
| **Sources and versions.** Each retrieved clause with its validity period on the requested date, the act that amended it, how it was found (search or graph edge) and its rerank score. | ![Sources table](docs/images/demo_sources.png) |
| **Subgraph.** Cross-reference and amendment edges in force on that date around the retrieved clauses. | ![Subgraph](docs/images/demo_graph.png) |
| **Same LLM without retrieval (B0).** Shown only for comparison: four of its six self-reported citations point to clauses that do not exist. | ![No-RAG comparison](docs/images/demo_no_rag.png) |

## Results

500-question test set, run `m19-test`; full report with confidence intervals and per-type breakdown
in [`docs/m19_test_summary.md`](docs/m19_test_summary.md) and
[`reports/m19-test/report.md`](reports/m19-test/report.md).

| Metric | Graph RAG (G) | Hybrid + rerank (B3) | BM25 only (B1) | No retrieval (B0) |
| --- | ---: | ---: | ---: | ---: |
| Recall@5 | **84.3** | 81.7 | 74.1 | — |
| MRR@10 | **79.6** | 75.7 | 69.9 | — |
| Answer fully correct (LLM judge, 201 q.) | 46.3 | 48.3 | 49.3 | 13.4 |
| Correct clause version (time-dependent q.) | 84.0 | 86.0 | 87.5 | 38.0 |
| Cites a gold clause | 77.8 | 78.7 | 77.3 | 0.4 |
| Citations in force on the date | 100 | 100 | 100 | 96.9 |

- Retrieval: G beats BM25 by **+10.3 Recall@5** and the hybrid baseline by +2.6 (Holm-adjusted
  p < 0.05). The fine-tuned models add **+3.6 Recall@5 / +5.1 MRR@10** over the base models
  (p = 0.004 / < 0.001).
- Grounding: compared with the same LLM answering from memory (B0), RAG answers are correct 3.5×
  as often, and B0 fabricates on average 0.55 citations per answer.
- A human grader scored 100 sampled G answers from the previous run `m14-test` (same models, older
  post-checks): 52 % fully correct vs. 44 % by the judge on the same answers; human–judge agreement
  κ = 0.41.

### What did not work

- **Better retrieval did not turn into better answers.** Graph expansion brings linked clauses into
  the candidate pool but gives no Recall@5 gain over the same pipeline without it, and neither graph
  expansion nor fine-tuning changes answer correctness significantly. The bottleneck is the generation
  step with an open ~14B model: on a dev set, only half of the questions whose context already held
  every gold clause were answered fully correctly.
- Multi-hop questions remain weak (21 % fully correct for G).

### Limitations

- **No test question was written by a human.** 340 questions were drafted by `gpt-oss-20b` and
  reviewed by Claude; 160 were drafted and then corrected by Claude. The author confirmed the review in
  aggregate; in the human-graded sample, 93/100 reference answers were judged correct.
- The LLM judge agrees only moderately with independent labels (κ ≈ 0.4), so answer-quality numbers
  are indicative; retrieval and citation metrics are deterministic.
- Some extraction rules and post-checks were derived while analysing errors on the same gold set, so
  extraction F1 may be optimistic.
- Data cut-off: 03/11/2026. A few amending acts outside the document list are not applied.

## Tech stack

Python 3.11 · uv · pydantic · NetworkX / Neo4j · FAISS · custom BM25 · PyTorch · transformers ·
sentence-transformers · vLLM · Gradio · pytest / ruff / GitHub Actions.

Models (all self-hosted, revisions pinned): generator `Qwen/Qwen3-14B-AWQ`; judge and training-data
generator `Mistral-Small-3.2-24B` (AWQ), a different model family from the generator; embedding
`AITeamVN/Vietnamese_Embedding` and reranker `AITeamVN/Vietnamese_Reranker`, both fine-tuned.

## Quick start

```bash
uv sync
uv run pytest -q -m "not slow and not gpu"     # offline: fake LLM, small fixture graph
uv run python -m scripts.eval smoke --fake      # end-to-end evaluation on 20 fake questions
uv run --group demo python app/app.py --fake    # demo UI on the fixture graph with a fake model
```

The raw legal documents (`data/raw/`) and large artifacts (index, LLM outputs, caches) are not in the
repository; run artifacts are attached to the GitHub Releases (`m08-extract-v1` … `m19-final-v1`).
The full pipeline (ingest → amendments → graph → index → retrieve → answer → eval) and its commands are
documented in [`CLAUDE.md`](CLAUDE.md) §5; GPU steps run on a rented machine via `scripts/gpu/`.

## Repository layout

```
src/trafficlaw/
  registry/  ingest/     document list, parsing, amendment application, clause versions
  graph/                 graph build, GraphStore (NetworkX / Neo4j), entity extraction
  retrieval/             chunking, BM25, FAISS, hybrid, graph expansion, rerank, validity filter
  llm/                   client, self-hosted provider, cache, retry, prompts
  pipeline/  verify/     answer generation, number and citation verification
  train/                 hard-negative mining, embedding and reranker fine-tuning
  eval/  report/         QA dataset tools, evaluation runner, statistics, report generation
  demo/                  Gradio demo logic (app/ holds the entry point)
docs/                    per-module results (m10 … m19)
reports/                 generated evaluation reports
```

## Notes

Developed with [Claude Code](https://claude.com/claude-code) as a coding assistant; design decisions,
evaluation protocol and review are documented module by module in `CLAUDE.md` and `docs/`.

Answers are for reference only and are not legal advice.
