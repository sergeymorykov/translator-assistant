# Architecture

The application is event-driven.

Every module has exactly one responsibility.

Communication is performed only through EventBus.

UI never contains business logic.

No global variables.

Every service is replaceable.

Every module must be independently testable.

Streaming is preferred everywhere.

Audio processing never blocks UI.

Every public function has type hints.

Maximum file length:
300 lines.

Maximum function length:
40 lines.

Target latency:
less than two seconds.