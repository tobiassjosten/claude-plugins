# Domain-driven design

Apply these to the code the task writes or changes; propose a wider rename, move or split to the user rather than make it.

- Name types, methods and modules in the words the business uses, one term per concept: if the business says "policy holder", write `PolicyHolder`, not `User` or `Customer`. Rename what someone in the business would not recognise, and reconcile synonyms into one term.
- Put behaviour on the domain object whose data and invariants it concerns, never in a service, manager or controller "for now". When unsure where a method goes, ask which object's invariants it protects. A domain class with only getters and setters is a design leak: move the logic in.
- Group objects that must stay consistent together into an aggregate with one root. Outside code goes through the root only; the root enforces the invariants. Reference another aggregate by its id, never by holding the object.
- Model money, quantities, dates, ranges and identifiers as immutable value objects compared by value, not as bare strings or numbers.
- Record what happened as domain events named in the past tense (`PolicyRenewed`, not `RenewPolicy`). The domain raises them; downstream concerns react to them, and the domain never calls those concerns directly.
- Keep bounded contexts apart: the same word (`Account`) may mean different things in two contexts, so give each its own model and translate at the boundary rather than share one type.
