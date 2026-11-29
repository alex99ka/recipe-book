# Phase 1 deploy: the app API (`/api/v1`) on the Pi

What phase 1 adds to the recipe server:
- `server/api.py`: the JSON API the Android and web app will use.
- `server/accounts.py`: Google sign-in and to-do households, read from Firebase.
- `server/books.py`: which household owns which recipe.
- `server/migrate_books.py`: puts your existing recipes into your household's book.
- `server/tests/`: 36 tests (book isolation, invite-only access, limits, the Funnel guard).

The LAN web pages and the panel keep working unchanged. `app.py` gains two lines
at the end that register the API.

## 1. Service account (once, on the PC)

It is read-only: it verifies sign-ins and reads households. It is separate from
the notifier's account.

```sh
gcloud iam service-accounts create recipe-server --project alex-todo-shopping \
  --display-name "Recipe server (read-only)"
for role in roles/datastore.viewer roles/firebaseauth.viewer; do
  gcloud projects add-iam-policy-binding alex-todo-shopping \
    --member serviceAccount:recipe-server@alex-todo-shopping.iam.gserviceaccount.com \
    --role $role
done
gcloud iam service-accounts keys create ~/.keystores/recipe-server-service-account.json \
  --iam-account recipe-server@alex-todo-shopping.iam.gserviceaccount.com
```

`firebaseauth.viewer` is needed because the API checks whether a sign-in was
revoked.

## 2. Your uid

Firebase console > Authentication > Users > your Google account > copy the
**User UID**. Add it to `deploy/recipe-server/.env` on the Pi:

```
ADMIN_UIDS=<your uid>
```

Optional settings, shown with their defaults:

```
MAX_CREATES_PER_BOOK_PER_MONTH=100
CORS_ORIGINS=https://localhost,capacitor://localhost,http://localhost:8100,https://alex-recipe-book.web.app,https://alex-recipe-book.firebaseapp.com
```

## 3. Deploy

The checkout on the Pi is `~/docker/trmnl-recipes` (plain files, not a git repo).
From the PC:

```sh
scp -i ~/.ssh/pi5 ~/.keystores/recipe-server-service-account.json \
    alex99ka@pi5-home-server.local:docker/trmnl-recipes/deploy/recipe-server/service-account.json
scp -i ~/.ssh/pi5 -r server/*.py server/requirements*.txt server/tests \
    alex99ka@pi5-home-server.local:docker/trmnl-recipes/server/
scp -i ~/.ssh/pi5 deploy/recipe-server/docker-compose.yml \
    alex99ka@pi5-home-server.local:docker/trmnl-recipes/deploy/recipe-server/
```

On the Pi:

```sh
cd ~/docker/trmnl-recipes/deploy/recipe-server
chmod 600 service-account.json
# a backup first: the migration only adds rows, but cheap insurance
docker compose exec db pg_dump -U recipes recipes > ~/recipes-backup-$(date +%F).sql
docker compose up -d --build
docker compose logs --tail 30 recipe-server
```

The key file must be in place **before** `up`. Otherwise Docker creates an empty
directory with that name, and the API fails while the LAN pages keep working.

## 4. Migrate your book

```sh
docker compose exec recipe-server python migrate_books.py          # dry run: counts only
docker compose exec recipe-server python migrate_books.py --apply
```

It finds your household through `ADMIN_UIDS`. If you are in more than one, it
lists them and asks for `--household <id>`. It is safe to run again. Recipes added
later through the LAN pages or Mealie join the same book automatically.

## 5. Tailscale Funnel (public HTTPS for `/api/v1` only)

Tailscale already runs on the Pi as the `tailscale` Docker container (host
network, compose in `~/tailscale`), node `pi5-home-server-ts`, and Funnel is
already approved for the tailnet. Do not install it on the host as well. Expose
only the API path, beside the existing `:8443` Funnel:

```sh
docker exec tailscale tailscale funnel --bg --https=443 --set-path=/api/v1 http://127.0.0.1:8001/api/v1
docker exec tailscale tailscale funnel status
```

`--set-path` keeps the `/api/v1` prefix (checked). `--bg` survives reboots. To
undo: `docker exec tailscale tailscale funnel --https=443 --set-path=/api/v1 off`.

## 6. Check it from outside

The PC is on the tailnet, so a plain request takes the private path. To go
through the public Funnel entry instead, resolve the name with public DNS and pin
it (PowerShell):

```powershell
$h = "pi5-home-server-ts.tail4f470e.ts.net"
$ip = (Resolve-DnsName $h -Server 1.1.1.1 -Type A -DnsOnly | ? Type -eq A)[0].IPAddress
curl.exe -s --resolve "${h}:443:$ip" "https://$h/api/v1/health"
```

| Request | Expected (all confirmed 2026-10-15) |
|---|---|
| `/api/v1/health` | `{"ok":true}` |
| `/api/v1/me` | `401 {"error":"unauthenticated"}` |
| `/`, `/settings`, `/device/current`, `/api/v1/../settings` | 404 |

Even if Funnel were ever set to forward everything, the server refuses
non-API paths that arrive through a proxy (`Tailscale-Funnel-Request` /
`X-Forwarded-*` headers). The panel and the LAN pages are only ever reached
directly.

## Running the tests

They need a throwaway Postgres. On the Pi, using a temporary container:

```sh
docker run -d --rm --name recipes-testdb -e POSTGRES_PASSWORD=t -e POSTGRES_DB=t postgres:16-alpine
docker run --rm --network container:recipes-testdb \
  -e TEST_DATABASE_URL=postgresql://postgres:t@localhost:5432/t \
  recipe-server-recipe-server sh -c "pip install -q -r requirements-dev.txt && python -m pytest tests -q"
docker stop recipes-testdb
```

## What the app will call

All calls send `Authorization: Bearer <Firebase ID token>`. `X-Book: <key>` is
optional and picks a book from `/me`.

| Method | Path | |
|---|---|---|
| GET | `/me` | account, books, current book, monthly count |
| GET | `/cookbooks` | cookbooks in this book with counts and signed cover URLs |
| GET | `/recipes?q=&cookbook=&tag=&minStars=` | summaries |
| GET | `/tags` | tags and categories used in this book |
| GET | `/recipes/{id}` | full recipe; starts the Hebrew translation if missing |
| POST | `/recipes` `{url}` or `{text}`, optional `collections: [id]` | 202 `{id}`; Hebrew, photo and tags follow |
| POST | `/recipes/upload` (multipart `source`, optional `photo`) | from a photo of a recipe or a PDF |
| PATCH | `/recipes/{id}` `{name, tags, categories, sourceUrl}` | |
| DELETE | `/recipes/{id}` | |
| PUT | `/recipes/{id}/photo` (multipart `photo`) | |
| PUT | `/recipes/{id}/rating` `{stars}` | 0.5–5 in half steps, or null |
| GET/PUT | `/recipes/{id}/prices` | |
| POST | `/recipes/{id}/shopping-list` `{lines?}` | `{url}` that opens the to-do app's import |
| GET | `/collections` | the book's own cookbooks, with counts and a cover |
| POST | `/collections` `{title}` | 201; shared by everyone in the book |
| PATCH / DELETE | `/collections/{id}` | rename; delete (its recipes stay) |
| PUT / DELETE | `/collections/{id}/recipes/{recipeId}` | a recipe can be in any number of them |
| GET | `/recipes?collection={id}` | a cookbook's recipes, in the order added |
| GET | `/images/{id}?v&sig`, `/covers/{name}?sig` | signed, no token (for `<img>`) |
| GET | `/health` | no token |

Errors are `{"error": code, "message": Hebrew text}`. The codes are
`unauthenticated` 401, `not_invited` 403, `not_found` 404, `rate_limited` and
`monthly_cap` 429, `backend_unavailable` 502, plus validation codes (422/413/415).
