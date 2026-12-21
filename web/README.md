# Atlas web app

For both the planning service and the web app, follow the [project setup](../README.md#try-it-locally).

To run just the review screens from this directory, use `npm ci` followed by `npm run dev`. The Cloudflare Vite plugin provides a local D1 database under `.wrangler/`. The app initializes its tables on first use.

The live graph needs the Python service on port 8765. If it is offline, the review screens still work. Both APIs assume a trusted local user.
