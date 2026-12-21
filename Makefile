.PHONY: part1-test part1-trace part2-test part2-benchmark part2-benchmark-live part2-demo part3-test part3-benchmark part3-benchmark-live part3-demo part4-test part4-benchmark part4-demo part5-generate part5-test part5-evaluate part5-demo runtime-test runtime-dev live-demo

part1-test:
	uv run --extra dev python -m pytest -q

part1-trace:
	uv run apm-part1-trace

part2-test:
	uv run --extra dev python -m pytest -q tests/part2

part2-benchmark:
	uv run apm-part2-benchmark

part2-benchmark-live:
	uv run apm-part2-benchmark --live

part2-demo:
	uv run apm-part2-demo

part3-test:
	uv run --extra dev python -m pytest -q tests/part3

part3-benchmark:
	uv run apm-part3-benchmark

part3-benchmark-live:
	uv run apm-part3-benchmark --live

part3-demo:
	uv run apm-part3-demo

part4-test:
	uv run --extra dev python -m pytest -q tests/part4

part4-benchmark:
	uv run apm-part4-benchmark

part4-demo:
	uv run apm-part4-demo

part5-generate:
	uv run apm-part5-generate --output data/frozen-contract-v1

part5-test:
	uv run --extra dev python -m pytest -q tests/part5
	npm --prefix web test

part5-evaluate:
	uv run apm-part5-evaluate

part5-demo:
	uv run apm-part5-demo

runtime-test:
	uv run --extra dev python -m pytest -q tests/bridge

runtime-dev:
	uv run apm-runtime --db .apm/web-planning.sqlite

live-demo:
	@uv run apm-runtime --db .apm/web-planning.sqlite & runtime_pid=$$!; \
	trap 'kill $$runtime_pid 2>/dev/null || true' EXIT INT TERM; \
	APM_RUNTIME_URL=http://127.0.0.1:8765 npm --prefix web run dev
