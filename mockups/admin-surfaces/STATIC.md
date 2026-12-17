# Static mock (named exception)

These mocks are static HTML/ES modules, not live-component `mock.tsx` pages, under the frontend-mockup-loop's
exception (b): the surfaces have no buildable components yet. The LiteLLM plugin is a new Vite entry (task 6.3) that
runs inside LiteLLM's iframe, and the group-admin pages are new web-client views (task 5.x). The mocks reuse the
shipped web client's tokens and components (`styles/tokens.css`, `js/components/ui.js`, KeyConnect style) and run
inside the real LiteLLM 1.109.1 through `litellm/`. Scoring: `mockups/admin-surfaces/score/` (axe-core + rubric in code).
