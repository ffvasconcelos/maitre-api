# Maitre API

The **Maitre API** is the backend for **Maitre**, an order management system designed for restaurants, coffee shops, snack bars, and other food-service businesses.

> 🚧 **Work in Progress (WIP)**
> 
> This project is still in development. Features and implementation details may change as development progresses.

## What is Maitre?

The name **Maitre** is inspired by the French term [*maître d'hôtel*][maitre-d], which refers to the person in charge of a restaurant.

The project was inspired by [Restaurante UAI][uai], my family's 35-year-old business in the heart of Minas Gerais, where I grew up, worked, and faced many day-to-day challenges. I wanted to draw on these experiences and my knowledge to build a solution that could make order workflows simpler and more efficient.

## Features

- Manage tables;
- Manage products;
- Create orders;
- Add products to clients' orders;
- Finish orders;
- Automatically update table states.


## Tech stack

The project uses the following technologies to build a backend application.

- Python - Programming language;
- PostgreSQL - Database;
- uv - Dependency and project management;
- Alembic - Database migrations;
- FastAPI - API framework;
- Pydantic - Data validation and settings;
- Pytest - Testing framework.

## Getting Started

### Prerequisites

- [Python 3.13 or higher][python];
- [uv][uv];
- [PostgreSQL 17][postgresql] or [Docker][docker];

### Installation

From the repository root, install the project dependencies with uv:

```bash
uv sync
```

This creates the project environment and installs the application and development dependencies.

### Environment Configuration

Create a local `.env` file from the example:

```bash
cp .env.example .env
```

Set `POSTGRES_DB`, `POSTGRES_USER`, and `POSTGRES_PASSWORD` to the database name and credentials you want to use. Set `POSTGRES_HOST` and `POSTGRES_PORT` to the host and port where PostgreSQL is reachable. The example values are intended for local development.

Credentials are used as supplied; do not URL-encode special characters in `.env`. SQL and connection-pool logging are disabled by default. Set `SQL_ECHO=true` or `SQL_ECHO_POOL=true` to enable them when debugging.

### Pre-commit

Install the Git hooks once after cloning the repository:

```bash
uv run pre-commit install
```

Before each commit, the hooks check Python linting and formatting with Ruff,
validate YAML and TOML syntax, and look for merge conflict markers. Gitleaks
scans staged changes for potential secrets. A failed check blocks the commit
without modifying files.

To run the checks against all tracked files without creating a commit:

```bash
uv run pre-commit run --all-files
```

Gitleaks still scans staged changes when invoked with `--all-files`.

### Database Setup and Migrations

Start PostgreSQL 17 locally, or start the repository's PostgreSQL container:

```bash
docker compose up -d postgres
```

The Compose service reads the database name, user, and password from `.env` and exposes PostgreSQL on port `5432`. If you use a local PostgreSQL installation instead, make sure its database and credentials match `.env`.

Apply the database migrations:

```bash
uv run alembic upgrade head
```

### Local Keycloak

Set `KEYCLOAK_DB`, `KEYCLOAK_DB_USER`, `KEYCLOAK_DB_PASSWORD`, `KEYCLOAK_ADMIN` and `KEYCLOAK_ADMIN_PASSWORD` in `.env` as shown in `.env.example`. Start Keycloak and its dedicated PostgreSQL 17 instance with:

```bash
docker compose up -d keycloak
```

Keycloak runs in development mode at http://127.0.0.1:8080 and initializes its own tables. Its database is reachable inside Compose at `keycloak-postgres:5432` and persists in `keycloak_postgres_data`. PostgreSQL uses the database credentials above when it first initializes the volume.

### OAuth 2.0 and client roles

Once Keycloak is ready, run the local development setup from the repository root.

```bash
uv run python scripts/setup_keycloak.py
```

The script uses the local bootstrap admin credentials in `.env` at `http://127.0.0.1:8080`. It creates missing realm, clients, client roles and audience mappers, and enforces PKCE S256 for Bruno and Swagger. It can be run again. It provisions three staff groups and the confidential service client `maitre-user-creator`. The script stores its secret in the local Git-ignored `.env` with owner-only access. Restart the API after setup. It does not create employee accounts or grant existing users a staff role.

1. In the [Keycloak console](http://127.0.0.1:8080/admin/), select the **maitre** realm and open **Users**. Select an existing user or create one and set a password under **Credentials**.
2. Under **Role mapping**, choose **Assign role**, filter by clients and select a role belonging to **maitre-api**. Realm roles and roles for other clients do not grant access.
3. Start the API as described below. Open [Swagger UI](http://127.0.0.1:8000/docs), click **Authorize**, use the public client `maitre-swagger` with no secret and sign in. Alternatively, fetch an access token in the Bruno collection with `maitre-bruno`. Sign in again after role changes.

| Operation | Allowed client roles |
| --- | --- |
| Read products, tables or orders, open orders and add items | waiter, cashier, admin |
| Close or cancel an order | cashier, admin |
| Create a product, table or user | admin |

#### Sign-in and session lifetime

Keycloak owns accounts, credentials and sessions. The API uses the pair of issuer and subject (`iss`, `sub`) to identify an account. There is no local user table or password hash in the Maitre database. Run the versioned [realm setup](scripts/setup_keycloak.py) after starting Keycloak. Its `migrate_staff_v1` step adds missing client roles and groups, preserves direct assignments and stops on conflicting group mappings. Alembic continues to manage restaurant data.

Use the issuer from `OAUTH_ISSUER` and the registered redirect URI for the client. Bruno and Swagger handle Authorization Code with PKCE S256. The browser sends login credentials to Keycloak. Submit the access token as a bearer token to the API.

| Action | Keycloak path relative to the issuer | Client behavior |
| --- | --- | --- |
| Login | `GET /protocol/openid-connect/auth` | Request a code with a PKCE challenge and check the returned state. |
| Exchange | `POST /protocol/openid-connect/token` | Submit the code, verifier, redirect URI and client ID with `grant_type=authorization_code`. |
| Renew | `POST /protocol/openid-connect/token` | Send `grant_type=refresh_token`, client ID and the current refresh token as form data. Store the returned token pair. Sign in again on `invalid_grant`. |
| End session | `POST /protocol/openid-connect/logout` | Send client ID and refresh token as form data, then discard both tokens. |

The API validates signed access tokens locally and rejects expired tokens with 401. Logout prevents further refresh. An issued access token can still work until its `exp`, including after a permission change. Obtain a fresh token to see the new roles. Only roles from `resource_access[OAUTH_AUDIENCE].roles` count. An authenticated caller without any staff role receives 403 even on `GET /users/me`.

#### Current user

Call `GET /users/me` with a staff access token to read your own `id`, `username`, `name`, `email`, `email_verified` and `roles`. The ID comes from `sub`. Missing profile fields are null. Only roles for the configured API client are included. Obtain a fresh token after changing your profile or roles.

#### Create a user

Send `POST /users` as a `maitre-api` admin. Supply `username`, `password`, optional `email` and exactly one `role` from `waiter`, `cashier` or `admin`. Use **Users → Create user** in Bruno. The API submits one creation request with the corresponding Keycloak group (`/maitre-waiter`, `/maitre-cashier` or `/maitre-admin`). The group grants the client role. In this test environment passwords are permanent (`temporary=false`). The API returns the email when supplied and leaves verification to Keycloak. Invalid email addresses return 422. A username or email conflict returns 409.

Only the backend service account needs `realm-management/manage-users` for this flow. That permission also allows editing and deleting accounts in Keycloak. Protect its secret and never put it in Bruno. The API exposes only user creation. Existing admins do not receive Keycloak management permissions through their app role. To bootstrap an admin, assign the first trusted user to the `maitre-admin` group in the Keycloak console and get a fresh token.

Only business routes require `Authorization: Bearer <access_token>`. Health checks and API docs are public. Missing or invalid tokens return 401, insufficient roles return 403, and signing key connection failures return 503.

The API expects Keycloak RS256 access tokens with the configured issuer and audience. Roles come from `resource_access[OAUTH_AUDIENCE].roles`. Use the same hostname throughout the login flow. Defaults in `.env.example` match the local setup. Set `OAUTH_JWKS_URL` only to override the certificate endpoint. Outside development, use HTTPS, a dedicated realm and deployment-specific redirect URIs. Keep development credentials local.

#### Verify the integration

With Docker running, use `uv run pytest tests/test_keycloak_integration.py --no-cov` for the isolated integration tests or `uv run pytest` for the full coverage gate. The integration suite creates disposable Keycloak and PostgreSQL instances. It exercises an existing account across two provisioning runs, PKCE login, invalid credentials, access-token expiry with an advanced verifier clock, refresh, logout, duplicate registration and the permission matrix. It never uses the local realm for account changes.

### Running the Application

Start the development server from the repository root:

```bash
uv run uvicorn maitre_api.main:app --reload --host 127.0.0.1 --port 8000
```

The API is available at [http://127.0.0.1:8000](http://127.0.0.1:8000).

### Running Tests

Run the test suite from the repository root:

```bash
uv run pytest
```

Pytest also reports code coverage and enforces the project's 90% coverage threshold. Make sure the `.env` file is configured before running the tests. Docker must be running: the integration tests use Testcontainers to start an isolated PostgreSQL 17 instance and apply the Alembic migrations. They cover the HTTP order lifecycle, transaction rollback, database constraints, and concurrent order creation.

### Continuous Integration

The `maitre-ci` workflow runs on pull requests targeting `main` or `develop`
and on pushes to either branch. It checks linting and formatting with Ruff
and runs the full Pytest suite, including PostgreSQL integration tests,
with a minimum coverage of 90%.

Results are available in the pull request checks and on the
[GitHub Actions tab](https://github.com/ffvasconcelos/maitre-api/actions).

### Pagination

`GET /products` and `GET /orders` accept `page` (starting at 1, default 1)
and `size` (1–100, default 20). They return an object with `items`, `page`,
`size`, and `total`. The total counts all matching records before pagination.
Results are ordered by creation time, newest first, with the ID as a
tie-breaker. A page beyond the last result returns HTTP 200 with an empty
`items` array. Invalid pagination parameters return HTTP 422.

Order filters (`table_id` and `status`) apply to both the returned items and the
total. `GET /tables` continues to return the full list as a JSON array.

Product filters also apply to both `items` and `total`. Use `name` to find a
literal fragment anywhere in the name, ignoring case, and `active=true` or
`active=false` to restrict the results by status. Both filters are optional and
can be combined, for example `GET /products?name=coffee&active=false&size=5`.

## API Documentation

### Swagger

The Swagger API documentation is available at `http://127.0.0.1:8000/docs`.

### Bruno

[Bruno][bruno] is a Git-friendly, open-source API client that makes it easier to manage, version, and share API collections using Git.

This project's API reference, created using Bruno, is available in the [maitre-api-reference][api-ref] repository.

## Architecture

The API separates HTTP delivery, use-case coordination, business rules, and persistence:

```mermaid
flowchart LR
    HTTP["HTTP · FastAPI"] --> App["Application · services and ports"]
    App --> Domain["Domain · entities and rules"]
    Infra["Infrastructure · SQLAlchemy"] --> App
    Infra --> Domain
```

Arrows show dependency direction. Services use repository ports; infrastructure implements them. Dependency providers connect the concrete adapters to the services.

- **Domain:** entities and state transitions, independent of HTTP and the ORM.
- **Application:** coordinates operations and transactions.
- **Infrastructure:** persists data and maps database models to domain entities.
- **HTTP:** validates requests, serializes responses, and translates business errors.

See [three technical decisions behind the design](docs/architecture.md): ORM decoupling, atomic transactions, and concurrency control.

## Roadmap

1. Stabilization and architectural improvements;
2. QA automation and CI/CD pipeline implementation;
3. New features:
    - User registration and authentication;
    - Role-based access control (RBAC);
    - Multi-tenant support.
4. Web application development and production deployment.


[uai]: https://www.google.com/maps/place/Restaurante+Uai/@-19.9595986,-43.4148184,17z/data=!3m1!4b1!4m6!3m5!1s0xa44929e6f0ab8f:0x267ed0df4d2c0dbc!8m2!3d-19.9595986!4d-43.4148184!16s%2Fg%2F1yfjhdm8k?entry=ttu&g_ep=EgoyMDI2MTAxMy4wIKXMDSoASAFQAw%3D%3D
[api-ref]: https://github.com/ffvasconcelos/maitre-api-reference
[maitre-d]: https://dictionary.cambridge.org/dictionary/english/maitre-d
[python]: https://www.python.org/downloads/
[uv]: https://docs.astral.sh/uv/getting-started/installation/
[postgresql]: https://www.postgresql.org/download/
[docker]: https://docs.docker.com/get-started/get-docker/
[bruno]: https://www.usebruno.com/
