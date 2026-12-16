# Customer-auth controller tests

From this directory:

```sh
npm ci
npm test -- --runInBand
```

Jest runs the service's native ES modules with Node's experimental VM modules.
The tests import the real controllers and `express-async-handler`, and replace
only the user model with a mock. No MongoDB connection, running server, `.env`
file or external API is needed.

Coverage includes registration validation and duplicate detection; successful
and rejected login; public profile responses; saving a supplied password or
preserving the existing value; logout; and lookup/create/save failures. Error
responses are checked in production mode, including suppression of stack traces.
These are controller unit tests, not end-to-end tests or validation of database
hooks, authentication middleware, token issuance or HTTP routing.

Jest and its imported globals are pinned to 29.7.0 for the Node 14 line used by
the existing Dockerfile. The Babel test dependency's Browserslist and Node
release-data versions are constrained to avoid a Node 18-only transitive
requirement; these packages are development dependencies.

The customer-auth GitHub Actions workflow runs these tests and lints the test
files on Node 14.21.3 and Node 24 when customer-auth files or its workflow change.
The Node 14 job installs npm 8 to read the existing version 3 lockfile.
