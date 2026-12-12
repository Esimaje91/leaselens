# LeaseLens frontend

React + TypeScript + Tailwind, built with Vite. See the [main README](../README.md) for how to run the
whole app, and [ADR 0011](../docs/adr/0011-frontend.md) for the design.

```bash
npm install          # first time
npm run dev          # http://localhost:5173 (the backend must be running on port 8000)
npm run typecheck && npm run lint && npm test && npm run build
npm run gen:api      # regenerate src/api/schema.d.ts after changing backend schemas
```
