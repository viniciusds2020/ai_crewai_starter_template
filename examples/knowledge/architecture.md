# Synthetic architecture reference

CrewAI organizes agents and tasks into a crew. A Flow coordinates execution, validation, and conditional routing.

A retrieval-augmented generation (RAG) pipeline retrieves bounded evidence before invoking agents. Vector retrieval identifies candidate chunks, metadata records their document and stable chunk identifiers, and the writer preserves citations.

Session memory provides continuity within an explicitly selected session. Previous generated notes are not independently verified sources.
