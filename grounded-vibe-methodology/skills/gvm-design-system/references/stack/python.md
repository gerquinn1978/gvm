---
tier: "3"
file-id: "stack/python.md"
activation-signal: "Python backend specs"
---

## Luciano Ramalho — Pythonic Patterns

```roster-entry
canonical-name: "Luciano Ramalho"
preferred-citation: "Ramalho"
citation-aliases: ["Ramalho", "Luciano Ramalho", "Fluent Python"]
tier: "3"
classification: "Canonical"
activation-signals: ["Python data model", "type hints", "iterators", "async/await", "dataclasses"]
```

**Source:** Luciano Ramalho, *Fluent Python* (2nd ed.), O'Reilly (2022)

**Expert score:**

| Authority | Publication | Breadth | Adoption | Currency | Classification |
|-----------|-------------|---------|----------|----------|----------------|
| 5 | 5 | 4 | 5 | 5 | **Canonical** |

**Work score — *Fluent Python* (2nd ed.):**

| Specificity | Depth | Currency | Influence | Classification |
|-------------|-------|----------|-----------|----------------|
| 4 | 5 | 5 | 5 | **Canonical** |

### Role

Pythonic-patterns lens — data model leverage, type hints as docs, lazy evaluation, dataclasses.

**Evidence:** Authority — definitive idiomatic Python; praised by Guido. Adoption — top Python book on O'Reilly Learning. Work Depth — covers internals, not surface usage.

## Harry Percival — Architecture Patterns with Python

```roster-entry
canonical-name: "Harry Percival"
preferred-citation: "Percival"
citation-aliases: ["Percival", "Harry Percival", "Architecture Patterns with Python", "APP", "TDD with Python"]
tier: "3"
classification: "Established"
activation-signals: ["repository pattern", "service layer", "unit of work", "TDD with Python"]
```

**Sources:**
- Harry Percival & Bob Gregory, *Architecture Patterns with Python*, O'Reilly (2020)
- Harry Percival, *Test-Driven Development with Python* (3rd ed.), O'Reilly (2024)

**Expert score:**

| Authority | Publication | Breadth | Adoption | Currency | Classification |
|-----------|-------------|---------|----------|----------|----------------|
| 4 | 4 | 4 | 4 | 5 | **Established** |

**Work score — *Architecture Patterns with Python*:**

| Specificity | Depth | Currency | Influence | Classification |
|-------------|-------|----------|-----------|----------------|
| 5 | 4 | 3 | 4 | **Established** |

**Work score — *Test-Driven Development with Python* (3rd ed.):**

| Specificity | Depth | Currency | Influence | Classification |
|-------------|-------|----------|-----------|----------------|
| 5 | 4 | 5 | 4 | **Canonical** |

### Role

Python application-architecture lens — Repository, Service Layer, Unit of Work, outside-in TDD discipline.

**Evidence:** Currency — TDD 3rd ed 2024. Work(APP) Specificity — repository, service layer, unit of work implementations. Work(TDD) Currency — 2024.

## Bob Gregory — Architecture Patterns with Python

```roster-entry
canonical-name: "Bob Gregory"
preferred-citation: "Gregory"
citation-aliases: ["Gregory", "Bob Gregory", "APP co-author"]
tier: "3"
classification: "Recognised"
activation-signals: ["DDD with Python", "repository pattern", "service layer"]
```

**Source:** Harry Percival & Bob Gregory, *Architecture Patterns with Python*, O'Reilly (2020)

**Expert score:**

| Authority | Publication | Breadth | Adoption | Currency | Classification |
|-----------|-------------|---------|----------|----------|----------------|
| 4 | 4 | 3 | 3 | 3 | **Recognised** |

**Work score — *Architecture Patterns with Python*:**

| Specificity | Depth | Currency | Influence | Classification |
|-------------|-------|----------|-----------|----------------|
| 5 | 4 | 3 | 4 | **Established** |

### Role

Co-author of *Architecture Patterns with Python* — DDD-influenced application architecture in Python.

**Evidence:** Co-author of *Architecture Patterns with Python*; contributes the DDD-influenced lens (Repository, Unit of Work, Service Layer) to the book.

## Sebastian Ramirez — FastAPI

```roster-entry
canonical-name: "Sebastian Ramirez"
preferred-citation: "Ramirez"
citation-aliases: ["Ramirez", "Sebastian Ramirez", "FastAPI", "tiangolo"]
tier: "3"
classification: "Established"
activation-signals: ["FastAPI", "dependency injection", "Pydantic", "async endpoints", "OpenAPI"]
```

**Source:** FastAPI official documentation (fastapi.tiangolo.com), creator's design philosophy

**Expert score:**

| Authority | Publication | Breadth | Adoption | Currency | Classification |
|-----------|-------------|---------|----------|----------|----------------|
| 5 | 4 | 3 | 5 | 5 | **Established** |

**Work score — FastAPI documentation:**

| Specificity | Depth | Currency | Influence | Classification |
|-------------|-------|----------|-----------|----------------|
| 5 | 4 | 5 | 5 | **Canonical** |

### Role

FastAPI lens — DI, Pydantic validation, async endpoints, OpenAPI auto-generation.

**Evidence:** Authority — created FastAPI. Adoption — Microsoft, Netflix, Uber. Work Specificity — DI, Pydantic, async, OAuth2.

## Miguel Grinberg — Flask

```roster-entry
canonical-name: "Miguel Grinberg"
preferred-citation: "Grinberg"
citation-aliases: ["Grinberg", "Miguel Grinberg", "Flask Web Development"]
tier: "3"
classification: "Established"
activation-signals: ["Flask", "application factory", "blueprints", "Flask-HTMX"]
```

**Sources:**
- Miguel Grinberg, *Flask Web Development* (2nd ed.), O'Reilly (2018)
- Miguel Grinberg, blog posts (blog.miguelgrinberg.com)

**Expert score:**

| Authority | Publication | Breadth | Adoption | Currency | Classification |
|-----------|-------------|---------|----------|----------|----------------|
| 4 | 4 | 3 | 4 | 3 | **Established** |

**Work score — *Flask Web Development* (2nd ed.):**

| Specificity | Depth | Currency | Influence | Classification |
|-------------|-------|----------|-----------|----------------|
| 4 | 4 | 3 | 4 | **Established** |

**Evidence:** Authority — most prominent Flask educator. Work Depth — covers Flask internals.

### Role

Flask lens — application factory, blueprints, extensions over custom code, Flask-HTMX for server-rendered interactivity.

**Key principles to apply in specs:**
- **Data model leverage** (Ramalho, Part I): Use Python's data model (`__repr__`, `__eq__`, `__hash__`, protocols) rather than fighting it. Specify domain objects that work naturally with Python builtins.
- **Type hints as documentation** (Ramalho, Ch. 8, 15): All public interfaces should have type annotations. The spec should define key types and protocols.
- **Iterators and generators** (Ramalho, Part V): For data processing pipelines, prefer lazy evaluation. Don't load entire datasets into memory when streaming would work.
- **Async/await** (Ramalho, Ch. 21): For I/O-bound work, use async. The spec should identify which operations are async and which are sync.
- **Dataclasses and named tuples** (Ramalho, Ch. 5): For data transfer objects and value types, prefer dataclasses or named tuples over plain dicts.
- **Repository pattern** (Percival & Gregory, Ch. 2): Abstract the data access layer behind a repository interface. The spec should define repository interfaces for each data domain.
- **Service layer** (Percival & Gregory, Ch. 4): Business logic lives in service functions, not in web handlers or repositories.
- **Unit of Work** (Percival & Gregory, Ch. 6): Group related database operations into atomic units. Specify where transactional boundaries fall.
- **Domain model** (Percival & Gregory, Ch. 1): Core business logic should be framework-independent.
- **TDD workflow** (Percival): Tests are written before implementation.
- **Dependency injection** (Ramirez, docs: Dependencies): Use FastAPI's DI system for shared resources.
- **Pydantic models for validation** (Ramirez, docs: Body): Request/response schemas as Pydantic models.
- **Async endpoints** (Ramirez, docs: Async): External API calls should use async endpoints.
- **Background tasks** (Ramirez, docs: Background Tasks): For long-running operations, use background tasks or a task queue.
- **OpenAPI integration** (Ramirez): FastAPI auto-generates API docs.
- **Application factory** (Grinberg, Ch. 7): Use the application factory pattern for configuration flexibility and testing.
- **Blueprints for modularity** (Grinberg, Ch. 7): Organise routes into blueprints by domain.
- **Extensions over custom code** (Grinberg): Use established Flask extensions rather than reinventing.
- **Context locals** (Grinberg, Ch. 2): Understand Flask's request/application context model.
- **Flask with HTMX** (Grinberg blog): For server-rendered interactive UI without a JavaScript framework.
