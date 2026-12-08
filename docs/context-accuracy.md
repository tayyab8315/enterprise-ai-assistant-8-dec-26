# Phase 19 — contextual accuracy

The router and independent reviewer must interpret abbreviations within the entire utterance and its conversation, preserving the current language/script and changing only requested semantic fields. No language-specific keyword routing or company-specific identifiers are introduced.

A clarification returned by a specialized handler now survives in authorized history even when the originating intent is database, documents, analysis or writing rather than clarification. Context resolution rejects clarification answers without an actual saved clarification and rejects a non-task anchor for a business retrieval task. Prior retrieved results remain excluded from routing context. History remains bounded and authorization-scoped.

Regression cases exercise English, Roman Urdu, Urdu and Arabic total-count corrections with mocked decisions. They verify orchestration contracts, not the provider's actual understanding or translation quality. Real language accuracy requires independently reviewed cases and live provider runs. No private snapshot records are committed.
