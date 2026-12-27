# Use the Git executable for the first ingestion slice

The initial deliverable needs to resolve releases, read their trees and compare merges against an explicit parent. A Python module backed by Git exposes those operations through a local CLI and can be exercised with a reproducible fixture before a database or web service is introduced.

Git provides object lookup, ancestry traversal and rename detection. IntelliRepo pins revision inputs to commit IDs and records shallow and truncated coverage. The local CLI computes its results on demand, so each invocation incurs Git subprocess overhead. We can measure that cost when indexing larger repositories and use the same module as the input to persistent ingestion.
