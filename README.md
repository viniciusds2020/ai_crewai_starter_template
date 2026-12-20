# CrewAI Starter Template — v1.0

A lightweight Python starter for building sequential multi-agent workflows with **CrewAI** and **Groq**. Created by Data-Flow LTDA.

## Architecture

```mermaid
flowchart LR
    A[Topic] --> B[CrewAI Researcher]
    B --> C[Research with sources]
    C --> D[CrewAI Writer]
    D --> E[Markdown article]
    B --> F[Web search]
    B --> G[Groq LLM]
    D --> G
```

The researcher uses a bounded web-search tool; the writer consumes the research task's context. Search results are untrusted inputs. The generated article requires human review and source verification.

## Installation

Python 3.10–3.13 is supported by the selected CrewAI release; Python 3.12 is recommended.

```bash
python -m venv .venv
source .venv/bin/activate  # Windows: .venv\Scripts\activate
python -m pip install -r requirements.txt
```

Copy `.env.example` to `.env` and enter your own Groq API key locally.
Do not commit the real file. Environment variables override values in the local file.

The default Groq model is `openai/gpt-oss-120b`. Set `GROQ_MODEL` to another supported Groq model ID (without the `groq/` prefix). Llama models can be used when your Groq account has access.

## Run

```bash
python main.py --topic "AI in finance" --output my-blog.md
```

The output must be a new Markdown file; an existing file is never overwritten. Use `--verbose` only for local debugging, since execution details may contain prompts and tool results.

## Tests

```bash
python -m unittest discover -s tests -v
```

Tests cover mocked execution, web-search output and real CrewAI construction without calling the LLM. They do not need real credentials or network access after installation. To validate the live workflow, configure a new valid Groq key and run the example above.

## Security and privacy

- Never commit API credentials, real customer data, or generated confidential reports.
- Rotate any exposed credentials immediately; deleting a file does not erase Git history.
- Use synthetic or anonymized examples only.
- OpenTelemetry is disabled by default and LiteLLM uses its bundled model metadata by default; these settings can be overridden through the environment.
- Review generated citations before publishing. This example is not a production security boundary.

## Roadmap

- v1.0: native CrewAI integration, pinned direct dependencies, CLI and unit tests.
- v1.1: YAML-driven configuration and structured output.
- v1.2: CrewAI Flows.
- Future: API, knowledge, memory, observability and deployment.

## Português

Template Python para criar sistemas multiagentes com CrewAI. O agente pesquisador consulta fontes públicas; o escritor recebe a pesquisa e gera um artigo Markdown. A configuração usa variáveis de ambiente e os testes unitários não dependem de uma chave real.
