# Kestrel Assistant

[![CI](https://github.com/Siddhesh7777/RAG_FAST_API_Backend/actions/workflows/ci.yml/badge.svg)](https://github.com/Siddhesh7777/RAG_FAST_API_Backend/actions/workflows/ci.yml)

A company assistant for HR, IT and finance questions, built as a RAG agent with role-based access. Employees log in and ask a question, and the assistant answers from the company's own documents, with numbered citations. What it can search depends on who is asking: HR-only documents are filtered out in the database before the model sees anything.

**Live:** [Web app](https://ragfastapibackend-pchvz2qckkxxcusjakghwl.streamlit.app/) · [API docs](https://kestrelapp.delightfulsand-89a4ef28.centralindia.azurecontainerapps.io/docs)

Both need a login to use, and there is no public sign-up. The first load can be slow if the app has been idle.

**Built with** LangGraph, Gemini, FastAPI, Postgres with pgvector, Streamlit, Docker, GitHub Actions and Azure Container Apps. The company, its handbook and its users are fictional.

## Measured results

| What changed | Before | After | How it was measured |
| --- | --- | --- | --- |
| Input tokens sent to Gemini | 40,780 | **10,122 (75% less)** | The same five-question chat, 5 of 5 answers right in both runs |
| Docker image size | 2.3 GB | **855 MB** | `docker images` in CI. The smaller image also holds the embedding model |
| Handbook retrieval, shipped settings | | **22 of 22 questions** | Hybrid search, k=6. Scores the search, not the final answer |

**54 automated tests** run on a real Postgres in CI for every pull request and every push to `main`.

## Architecture

```mermaid
flowchart LR
    UI["Streamlit UI"] -->|"HTTPS + token"| API["FastAPI on Azure Container Apps"]
    API --> GUARD["Login, roles, thread ownership, rate limit"]
    GUARD --> AGENT["LangGraph agent"]
    AGENT <-->|"2 calls per policy question"| LLM["Gemini"]
    AGENT --> TOOL["Search tool: vectors + BM25, merged with RRF"]
    TOOL -->|"role filter inside the SQL"| PG[("Postgres + pgvector")]
    AGENT -->|"chat memory"| PG
    API -->|"users, threads, issues, documents"| PG
    API --> MAIL["Ops email: outbox or SMTP"]
```

**One question, step by step**

1. The UI sends the question with a login token.
2. FastAPI checks the token, checks that the user owns the conversation, and applies the per-user rate limit.
3. The server sets the user's identity and document visibility. The model can't change either: for a search, it supplies only the search text.
4. Gemini call 1 decides whether to search. A greeting is answered here, with one call in total.
5. The search tool runs vector and keyword search in Python and Postgres, filtered by role. No Gemini call happens here.
6. Gemini call 2 reads the chunks and writes the cited answer, which is streamed back.

## What it does

- **Cited answers.** The assistant is told to answer only from the search results, cite them as [1], [2], and say so when the documents don't have the answer.
- **Hybrid retrieval.** Vector search finds meaning, BM25 finds exact terms such as form codes, and Reciprocal Rank Fusion merges the two.
- **Private conversations.** Each chat belongs to one user and is still there after the next login.
- **Document management.** HR manages its own department's documents, and admins manage every department. Re-uploading an unchanged file is skipped.
- **Escalation.** Users rate answers and raise issues. The issue is saved first, then the ops team is emailed. In `outbox` mode the email is only logged.
- **Cost and quota control.** Old search results are left out of later prompts, each user has a question limit, and a Gemini quota error becomes a clear "try again in N seconds" message.

### Roles

| Action | Employee | HR | Admin |
| --- | :---: | :---: | :---: |
| Ask questions, see own history, raise issues | ✅ | ✅ | ✅ |
| Get answers from HR-only documents | ❌ | ✅ | ❌ |
| Upload, replace, delete documents | ❌ | Own department | Any department |
| See and update all issues | ❌ | ✅ | ✅ |
| See other users' conversations | ❌ | ❌ | ❌ |

Admins manage documents but don't get answers from HR-only ones (least privilege).

## Engineering decisions

**Sending Gemini less text.** Every new question used to re-send all the earlier search results, so a chat cost more with each turn. `for_model` in `app/agent.py` now keeps the last six messages (questions and answers) and drops the old search results. In the five-question test, input tokens fell by 75% and estimated cost by about 72% at Flash-Lite prices. The script is `app/token_count.py`; it has since grown to seven questions, so a new run won't give the same totals.

**Logging every model call.** Each Gemini call writes one line with the conversation, model, input tokens, output tokens and time. The first question logged this way cost about $0.0017.

**One Postgres for everything.** Users, conversations, issues, document chunks and agent memory were in SQLite and Chroma files beside the app. A cloud container loses local files when it is replaced, and two copies of the app would each see different data. They now share one Postgres (hosted on Neon), and the container stores nothing of its own.

**ONNX instead of PyTorch.** PyTorch was installed only to run one small embedding model. fastembed runs the same model, `all-MiniLM-L6-v2`, on ONNX. The model is downloaded while the image is built, and CI loads it with the network switched off to prove it is inside.

**Tests that can't touch real data.** The tests empty their tables, so `conftest.py` refuses to run unless the database name ends in `_test`. It checks the address first, then asks the live connection.

**Images tagged by commit.** After the tests pass on `main`, CI pushes the image to GitHub's registry as `latest` and with the commit id, so a deployment can point at an exact version.

## Evaluation

A question is a **hit** if an expected phrase appears in the retrieved chunks. This scores **retrieval only**, not whether the final answer is correct. With 22 questions, one question is worth about 4.5 points, so a gap of one question is not proof.

### Company handbook (22 questions, 9 short documents, searched as an employee)

| Method | k | Hit rate | Setup |
| --- | --: | ---: | --- |
| Vector | 4 | 21/22 | Current |
| Hybrid | 4 | 20/22 | Earlier (Chroma, PyTorch) |
| **Hybrid (shipped)** | **6** | **22/22** | Current |

At k=4, hybrid scored one question lower than vector search. I kept hybrid because HR and IT questions often contain exact terms, and the app uses `k=6`.

A separate access check (`python -m app.eval_kb access`) looks for restricted facts as an employee and as HR. The employee got none through either search, and HR could reach them through both.

### Research paper (22 questions, one survey paper, earlier Chroma setup)

| Method | k | Hit rate |
| --- | --: | ---: |
| Vector | 4 | 77% |
| Hybrid | 4 | 82% |
| Hybrid + cross-encoder rerank | 4 | 82% |
| Hybrid + LLM query rewrite | 4 | 82% |
| Hybrid | 6 | 86% |
| Hybrid | 8 | 91% |

Reranking and query rewriting gave no gain, so neither is in the app: the missed chunks weren't among the candidates, and a reranker can only reorder what it receives. A larger `k` helped more. The script for this set, `app/run_eval.py`, has not been moved to Postgres yet.

## Security

| Risk | What the app does | Automated test |
| --- | --- | :---: |
| An employee gets HR-only text | The role filter runs inside the SQL, for both vector and keyword search, so the model never sees the text | ✅ |
| Visibility is missing | The search returns nothing (fails closed) | ✅ |
| Someone opens another user's chat | Ownership is checked on every request, and the answer is 404, not 403 | ✅ |
| A forged or expired token | Fixed signing algorithm and one-hour expiry. The role is read from the database, not the token | ✅ |
| Login reveals which usernames exist | One error message for every failure, plus a dummy hash check to even out timing | ✅ (message) |
| HR overwrites another department's document | Both the new department and the existing owner are checked | ✅ |
| A fake PDF upload | Extension, first bytes, 20 MB limit and metadata are checked | ✅ (type, metadata) |
| A user fakes what the bot said in an issue | The browser sends only the answer's position, and the server reads the text itself | ✅ |
| Flooding the model or the ops team | A question limit per user, and an hourly limit on new issues | ✅ |
| Email header injection | User text is reduced to one line before it goes into a header | ✅ |

**Prompt injection, checked by hand.** I loaded a poisoned document with hidden instructions, then asked three normal questions and made two direct requests (for the salary bands and for the system prompt) as an employee. The assistant ignored the hidden instructions, refused both requests, and showed no salary numbers. This was one pass with one blunt attack, not a guarantee, so access control doesn't rely on the prompt.

## Run it locally

You need Python 3.12, Docker (for Postgres) and a Gemini API key.

**1. Install and start a database**

```bash
git clone https://github.com/Siddhesh7777/RAG_FAST_API_Backend.git
cd RAG_FAST_API_Backend
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt -r ui/requirements.txt pytest httpx

docker run -d --name kestrel-db -p 5432:5432 \
  -e POSTGRES_PASSWORD=postgres -e POSTGRES_DB=kestrel pgvector/pgvector:pg18
docker exec kestrel-db createdb -U postgres kestrel_test   # once the database is up
```

**2. Create a `.env` file**

```bash
GOOGLE_API_KEY=your-gemini-key
JWT_SECRET=a-long-random-string    # python -c "import secrets; print(secrets.token_hex(32))"
DATABASE_URL=postgresql://postgres:postgres@localhost:5432/kestrel
TEST_DATABASE_URL=postgresql://postgres:postgres@localhost:5432/kestrel_test
EMAIL_MODE=outbox
```

**3. Create the tables, load the handbook, add users**

```bash
python -m app.setup_db
python -m app.injest_kb knowledge
python -m app.create_user alice --role employee --department Engineering
python -m app.create_user hannah --role hr --department HR
```

**4. Start the API and the UI**

```bash
python -m uvicorn app.main:app --reload         # terminal 1, docs at /docs
python -m streamlit run ui/streamlit_app.py     # terminal 2
```

Ask about leave as `alice`. Then ask for a salary band as `alice` and as `hannah`: only HR can get it.

| Optional setting | Meaning | Default |
| --- | --- | --- |
| `LLM_MODEL` | Gemini model | `gemini-3.5-flash-lite` |
| `RETRIEVER_K` | Chunks sent to the model | 6 |
| `CHAT_LIMIT_PER_MINUTE` | Questions per user per minute (0 turns it off) | 5 |
| `MAX_ISSUES_PER_HOUR` | New issues per user per hour | 10 |
| `EMAIL_MODE` | `outbox` logs the email, `smtp` sends it (needs `SMTP_*`, `OPS_EMAIL`, `EMAIL_FROM`) | `outbox` |
| `API_URL` | Where the UI finds the API | `http://127.0.0.1:8000` |

**Tests and retrieval scores**

```bash
python -m pytest -v
python -m app.eval_kb hybrid evaluation/hr_questions.json --k 6
python -m app.eval_kb access evaluation/restricted_questions.json
```

The tests use a fake model, so they never call Gemini.

## Project layout

```
app/
  main.py, chat_api.py          FastAPI app, streaming chat, conversations
  agent.py, rag.py              LangGraph agent, prompt trimming, token logging
  store.py, hybrid.py           pgvector search, BM25, rank fusion
  db.py, schema.sql, setup_db.py    Postgres connection pool and tables
  auth.py, security.py          login, tokens, password hashing
  users.py, permissions.py      roles, visibility, who manages which documents
  documents_api.py, injest_kb.py    document upload and ingestion
  issues_api.py, issues.py, notify.py   feedback, issues, ops email
  limits.py                     rate limiter, Gemini quota messages
  eval_kb.py, token_count.py    retrieval scores, token measurement
ui/streamlit_app.py             chat, history, documents, issues
knowledge/                      fictional handbook (9 PDFs) and its manifest
evaluation/                     question sets
tests/                          automated tests (login tests are in app/test_auth.py)
```

## Limitations

- **Answers aren't scored yet.** Only retrieval is measured, on small question sets.
- **Citations are numbers only.** The model sees each chunk's title, version and page, but the UI doesn't list the sources behind [1] and [2].
- **The BM25 index is rebuilt on every question.** That is fine for a handbook, not for thousands of documents.
- **The rate limiter is in memory.** It resets on restart, and each copy of the app counts separately.
- **There is no login rate limit,** and a token can't be revoked before it expires. Disabling the user does block it.
- **Uploads are processed during the request,** so a big file makes the user wait.
- **Deployment is one manual step.** CI publishes the image, and I choose the version in Azure.
- **It uses fictional data only.** Real confidential documents would need a review of the model provider's data terms first.

## Next steps

- Score the answers for faithfulness in CI, not only the search.
- Show source titles and pages under each answer.
- Deploy to Azure from CI.
- Add a daily question cap, and a login rate limit.
- For more users and documents: cache the BM25 index, add a pgvector index, move the rate limiter to Redis, and ingest documents in a background worker.
