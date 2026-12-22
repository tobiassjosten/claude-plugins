# Hexagonal architecture (ports and adapters)

- Keep the core — domain and application code — free of infrastructure: no framework imports, HTTP, SQL, message brokers or drivers. It describes behaviour in its own vocabulary.
- Define ports in the core, as interfaces it owns: input ports for the use cases the outside world drives, output ports for what the core needs from it (repositories, gateways, clocks, id generators).
- Implement ports in adapters at the edge. HTTP handlers, CLI commands and queue consumers are inbound adapters; database, HTTP and file clients are outbound adapters. Adapters depend on the core, never the other way.
- For a new feature, name the use case and the outbound dependencies it needs, and define those ports before writing either side.
- Never put framework decorators or ORM mappings (`@Controller`, `@Entity`) on domain types: map adapter-side DTOs to domain objects at the boundary.
- When a dependency would point from the core to an adapter, invert it with a port.
- Wire adapters to ports only at the composition root (`main`, an entry point, a DI container); the core never knows which adapter runs.
- Test the core with in-memory or fake adapters; test each adapter against the contract of the port it implements.
