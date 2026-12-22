# SOLID

Apply these as heuristics for where a design will hurt under change, not as laws, and to the code the task writes or changes; propose a wider rename, move or split to the user rather than make it.

- Single responsibility: give each module one reason to change. When a class is touched by two unrelated kinds of requirement, split it before it grows further.
- Open/closed: add a new variant of behaviour as a new type rather than by editing an existing one. Replace a `switch` or `if`/`else` ladder on type with polymorphism.
- Liskov substitution: make every subtype usable wherever its base type is, without surprises. A subtype that weakens a postcondition, strengthens a precondition or throws where the base would not breaks the hierarchy: fix the hierarchy.
- Interface segregation: keep interfaces small and focused on what their clients use. When implementers leave methods empty or throw "not supported", the interface is too wide: split it.
- Dependency inversion: depend on abstractions, owned by the higher-level module that uses them, not by the lower-level one that implements them. When a high-level module imports a low-level one, introduce an interface on the high-level side and have the low level implement it.
- When a small change ripples across many modules, look for the missing abstraction.
