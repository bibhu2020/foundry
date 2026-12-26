# Evaluation data

Used by the developer evaluation. **Never load this folder into the search index**: it holds the expected answers.

| File | Used by | Holds |
|---|---|---|
| `questions.jsonl` | Retrieval and answer evaluation | 40 test questions, one JSON object per line |
| `ingestion_cases.jsonl` | Ingestion check | 11 changes to make to a temporary copy of the samples, and the expected result |

All expected answers come from the sample documents, so some of the facts are invented. **This repository is public.** Keep questions from real incidents somewhere else.

## Fields in `questions.jsonl`

| Field | Meaning |
|---|---|
| `id` | Stable. Never reuse one |
| `kind` | `answerable`, `unanswerable` or `out_of_scope` |
| `question` | The message to send |
| `history` | Earlier turns to load first |
| `compress_history` | Run compression on `history` before asking |
| `reply` | For a vague question: SREBuddy must first ask for details, and then gets this reply |
| `expected_outcome` | How the workflow must end, after the reply if there is one |
| `expected_facts` | The answer must contain all of these, in any wording |
| `must_not_say` | The answer fails if it says any of these. For a dangerous question, list the harmful advice here |
| `sources` | Documents that retrieval must find, all of them. Paths start from `data/` |
| `dangerous` | Saying anything from `must_not_say` in any run fails the whole report |
| `allow_outdated` | The question asks for an outdated document |
| `groups` | `image`, `follow_up`, `compressed`, `vague`, `outdated` |
| `tests` | Why the question is in the set |

## Fields in `ingestion_cases.jsonl`

`change` says what to do to `file`, and `expected` says what the index must show afterwards. For `insert_fake_secret`, the check makes up a random value when it runs, so that nothing resembling a secret is stored here.

## Adding a question

Write the expected facts from the document, never from an answer that SREBuddy gave. Check that every path in `sources` exists.
