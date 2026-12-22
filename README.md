# CyberTrace AI

An investigator-supervised, multi-agent intelligence platform for evidence preservation, structured information extraction, intelligence correlation and investigative profiling.

Developed for **TN Police Hackathon 2026 — Problem Statement 3: Agentic AI-Powered Interactive Honeypots for Cybercrime Suspect Identification and Profiling**.

## Overview

CyberTrace AI is designed to support authorized investigative engagements across messaging platforms and approved web environments.

The system preserves original communication evidence, processes unstructured information through specialized AI agents, identifies reviewable relationships and produces evidence-linked intelligence reports.

Its architecture separates original evidence from AI-generated interpretations, ensuring that findings remain traceable, reviewable and independently verifiable.

## Objectives

- Provide a common interface for authorized messaging-platform integrations.
- Preserve original digital evidence and verify its integrity.
- Coordinate specialized AI agents through a structured workflow.
- Convert unstructured communication into validated observations.
- Correlate current and historical intelligence within authorized boundaries.
- Generate evidence-linked profiles and investigative reports.
- Maintain investigator oversight, access control and auditability.

## System Architecture

CyberTrace follows a modular, database-first architecture with clearly defined component boundaries.

| Layer | Responsibility |
|---|---|
| Frontend | Investigator dashboard, evidence inspection and review |
| API | Validated application interfaces and authentication |
| Backend | Business logic, authorization and data management |
| Connector layer | Authorized external platform communication |
| Evidence database | Original records, integrity and provenance |
| Case database | Operational state, observations and intelligence |
| Agent layer | Specialized AI processing |
| LangGraph | Workflow coordination |
| Model gateway | Controlled language-model inference |

The system uses a modular FastAPI backend rather than independent microservices for every component.

## AI Agents

CyberTrace coordinates four core AI capabilities:

### Conversation Agent

Processes conversation history and incoming messages to produce contextual decisions and proposed responses within authorized engagement boundaries.

### Information Extraction Agent

Converts unstructured evidence into validated observations while preserving source references and contextual meaning.

### Intelligence Agent

Compares authorized observations and historical records to identify potential relationships, similarities and contradictions.

### Profiling Agent

Produces structured, evidence-linked profiles and reports while distinguishing verified information, unverified claims and AI-generated interpretations.

Agent outputs are validated before persistence. Agents do not independently control authorization or external communication.

## Database Architecture

CyberTrace uses two logically separated PostgreSQL databases.

### Evidence Database

Responsible for preserving original records, including:

- Captured communication events.
- Original payloads and associated metadata.
- SHA-256 digests.
- Evidence manifests and integrity checkpoints.
- Chain-of-custody records.
- Reliable evidence-transfer state.

Original evidence is protected through append-only controls and cryptographic verification.

### Case and Intelligence Database

Responsible for operational and derived information, including:

- Cases and investigator permissions.
- Authorized engagements and connected accounts.
- Conversation histories and proposals.
- Agent execution records.
- Structured observations.
- Intelligence relationships.
- Profiles, reviews and reports.

Original evidence remains separate from mutable interpretations and investigator decisions.

## Technology Stack

| Component | Technology |
|---|---|
| Programming language | Python 3.12 |
| Backend framework | FastAPI |
| Data validation | Pydantic |
| Database | PostgreSQL 16 |
| Database access | SQLAlchemy Core and psycopg 3 |
| Database migrations | Alembic |
| AI orchestration | LangGraph |
| Current model runtime | Ollama |
| Current model family | Qwen |
| Containerization | Docker Compose |
| Dependency management | uv |

## Development Approach

CyberTrace follows a dependency-aware, vertical-slice development methodology.

Shared data contracts, database constraints and component interfaces are established before integration. Backend, agent, frontend and connector development can then proceed in parallel.

Each implementation milestone delivers a testable feature spanning the relevant application layers.

## Repository Documentation

Detailed project documentation is maintained separately.

- [Development progress](docs/PROGRESS.md)
- [Architectural decisions](docs/DECISIONS.md)
- [Database design](docs/design/01-database-design.md)
- [FastAPI backend design](docs/design/02-fastapi-design.md)

## Local Development

### Prerequisites

- Git
- Docker and Docker Compose
- Make
- uv
- WSL2 for supported Windows development environments

### Environment Setup

Copy the example environment configuration, configure the required development values and initialize the database services.

```bash
cp .env.example .env
make up
```

Never commit environment files containing credentials or secrets.

### Development Commands

| Command | Description |
|---|---|
| `make up` | Start local database services |
| `make check` | Execute the project quality checks |
| `make test` | Execute automated tests |
| `bash scripts/db_check.sh` | Execute baseline database checks |
| `make down` | Stop local services |

## Security and Responsible Use

CyberTrace is designed exclusively for authorized investigative and controlled testing environments.

- Engagements require appropriate investigator authorization.
- Testing uses approved accounts, consenting participants and authorized websites.
- Original evidence is preserved separately from AI-generated information.
- Access is restricted according to case membership and permissions.
- AI-generated associations remain investigative leads until independently reviewed.
- Platform restrictions and authentication mechanisms must be respected.
- Unauthorized access, credential collection and financial transactions are outside the system's permitted scope.

## Project Status

CyberTrace is under active development.

The initial database foundation, API infrastructure, shared contracts, model gateway, capture and relay components have been implemented. Independent reviews and further integration tests remain pending.

Live platform integration and the complete multi-agent application workflow have not yet been verified. Development progress, test results and implementation limitations are recorded in the project documentation.
