# Builds the plugin and packs it as Navidrome wants it: manifest.json and plugin.wasm in one .ndp file.
VERSION := $(shell python3 -c "import json; print(json.load(open('manifest.json'))['version'])")

.PHONY: test build package clean

test:
	go mod tidy
	go test ./...

build:
	go mod tidy
	tinygo build -o plugin.wasm -target wasip1 -scheduler=none -buildmode=c-shared .

package: build
	zip -j siansabeats.ndp manifest.json plugin.wasm
	cp siansabeats.ndp ../dist/siansabeats-$(VERSION).ndp

clean:
	rm -f plugin.wasm siansabeats.ndp
