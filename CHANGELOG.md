# Changelog

## [0.1.6](https://github.com/HolyBitsLLC/ha-lumin-smart-panel/compare/v0.1.5...v0.1.6) (2026-12-16)


### Features

* **panel:** auto-register Lumin dashboard with controls and 24h power history ([#28](https://github.com/HolyBitsLLC/ha-lumin-smart-panel/pull/28), [db554c7](https://github.com/HolyBitsLLC/ha-lumin-smart-panel/commit/db554c71611c484a5394f25fdab13123a301e0aa))

### Bug Fixes

* **translations:** remove invalid brace placeholder from token error text ([#29](https://github.com/HolyBitsLLC/ha-lumin-smart-panel/pull/29), [b0810a8](https://github.com/HolyBitsLLC/ha-lumin-smart-panel/commit/b0810a8dd9d1dd50a06b82e908ad10619cbae0c5))

## [0.1.5](https://github.com/HolyBitsLLC/ha-lumin-smart-panel/compare/v0.1.4...v0.1.5) (2026-12-16)


### Bug Fixes

* **off-grid:** always create shed SOC numbers and accept battery payload variants ([#26](https://github.com/HolyBitsLLC/ha-lumin-smart-panel/pull/26), [1c81681](https://github.com/HolyBitsLLC/ha-lumin-smart-panel/commit/1c81681aa4bff7dce6ca6dba65c1b6cde91adc9c))

## [0.1.4](https://github.com/HolyBitsLLC/ha-lumin-smart-panel/compare/v0.1.3...v0.1.4) (2026-12-16)


### Features

* **off-grid:** read and control Lumin Off-Grid Manager / Smart Power Mode ([#25](https://github.com/HolyBitsLLC/ha-lumin-smart-panel/pull/25), [811e83a](https://github.com/HolyBitsLLC/ha-lumin-smart-panel/commit/811e83af7a18f0e3a6a6ef460deba793c3f32c6d))

### Bug Fixes

* **test:** replace the captured panel fixture with synthetic data ([#23](https://github.com/HolyBitsLLC/ha-lumin-smart-panel/pull/23), [e6be45a](https://github.com/HolyBitsLLC/ha-lumin-smart-panel/commit/e6be45aac523bf6fd04a4d8d046db56bc943a0b2))
* **energy:** stop integrating a stalled WebSocket and bound the interval ([#21](https://github.com/HolyBitsLLC/ha-lumin-smart-panel/pull/21), [41dd7ee](https://github.com/HolyBitsLLC/ha-lumin-smart-panel/commit/41dd7eec2f69918ae838ba339e74ff7bb665f14d))

## [0.1.3](https://github.com/HolyBitsLLC/ha-lumin-smart-panel/compare/v0.1.2...v0.1.3) (2026-12-01)


### Bug Fixes

* **release:** make release.py Python 3.8-safe and stop masking failed steps ([#19](https://github.com/HolyBitsLLC/ha-lumin-smart-panel/pull/19), [3467265](https://github.com/HolyBitsLLC/ha-lumin-smart-panel/commit/34672651af2b8adf9125030946cbdfcede0b0a65))
* **release:** release via a version PR, no protection bypass ([#18](https://github.com/HolyBitsLLC/ha-lumin-smart-panel/pull/18), [c4a2071](https://github.com/HolyBitsLLC/ha-lumin-smart-panel/commit/c4a2071e0cace6f8107feb5197cf8b332d08a950))

## [0.1.2](https://github.com/HolyBitsLLC/ha-lumin-smart-panel/compare/v0.1.1...v0.1.2) (2026-11-18)


### Bug Fixes

* **ci:** retire the unused Harbor image build and stop pushing manifest.json to master ([#14](https://github.com/HolyBitsLLC/ha-lumin-smart-panel/issues/14)) ([72be82c](https://github.com/HolyBitsLLC/ha-lumin-smart-panel/commit/72be82c3b9b3ec0a84cbc8d8c34c40ba7b6691b7))
* **sensor:** reunify paired 240V legs from the panel's own pairing ([#16](https://github.com/HolyBitsLLC/ha-lumin-smart-panel/issues/16)) ([9ae6480](https://github.com/HolyBitsLLC/ha-lumin-smart-panel/commit/9ae6480adb6178d5766b4d4a8a4e231ef65e120f))

## [0.1.1](https://github.com/HolyBitsLLC/ha-lumin-smart-panel/compare/v0.1.0...v0.1.1) (2026-11-16)


### Bug Fixes

* **auth:** accept every documented token paste and name the rejected ones ([32b710a](https://github.com/HolyBitsLLC/ha-lumin-smart-panel/commit/32b710a62fa72ce92025aaee620ef5a9caa5c85e))
* **auth:** startup refresh crashes setup; failed proactive refresh skips the local panel ([e8beb15](https://github.com/HolyBitsLLC/ha-lumin-smart-panel/commit/e8beb1586080c50bebcec282d0ed5d86630f02d4))

## 0.1.0 (2026-11-11)


### Features

* add energy sensors for HA Energy dashboard support ([d606ace](https://github.com/HolyBitsLLC/ha-lumin-smart-panel/commit/d606ace63103811ac650cd8589aeb18fdc27b2c9))
* add release-please for automated versioning and HACS upgrades ([3d105a6](https://github.com/HolyBitsLLC/ha-lumin-smart-panel/commit/3d105a65f88784cca406db81fddf41e1a75ec68b))
* auto-refresh Auth0 tokens to prevent expiry ([0e9c0b2](https://github.com/HolyBitsLLC/ha-lumin-smart-panel/commit/0e9c0b23db853b71a74b04fa50823d4a4d860088))
* **image:** build the Harbor payload image in this repository on the self-hosted runners ([4da6430](https://github.com/HolyBitsLLC/ha-lumin-smart-panel/commit/4da6430487c9052b0699f776faf58bc872abf431))
* **image:** pin the inlined Kaniko mirror and guard it against drift ([c0a306d](https://github.com/HolyBitsLLC/ha-lumin-smart-panel/commit/c0a306daf9d4319a5ff161d8f6e1b9f5ca78f9ae))
* Lumin Smart Panel custom integration for Home Assistant ([0731510](https://github.com/HolyBitsLLC/ha-lumin-smart-panel/commit/07315103dd768a37a1737a818a496f104c3b270f))
* single-field token input — paste full JSON blob from Local Storage ([bfc895f](https://github.com/HolyBitsLLC/ha-lumin-smart-panel/commit/bfc895fb925aa2b4fe0f2b98b4f4bc1b92813f2a))


### Bug Fixes

* add diagnostic logging and catch LuminConnectionError in config flow ([f7d141d](https://github.com/HolyBitsLLC/ha-lumin-smart-panel/commit/f7d141dc19fb325495c44fbddd41114491886489))
* **auth:** refresh the Auth0 token at startup and on every 401 ([87147d8](https://github.com/HolyBitsLLC/ha-lumin-smart-panel/commit/87147d877bf19fba0357de122b2b5954bf89b8a1))
* avoid blocking ssl.create_default_context() in event loop ([6e82f1d](https://github.com/HolyBitsLLC/ha-lumin-smart-panel/commit/6e82f1ddba92dc19fce4c95a96808f75b9995d8b))
* **ci:** green the lint and test jobs on master's inherited red ([e7730b2](https://github.com/HolyBitsLLC/ha-lumin-smart-panel/commit/e7730b2eed7db65ad7036b0c9197b837f87e2498))
* handle truncated JSON in token parser with regex fallback ([a218710](https://github.com/HolyBitsLLC/ha-lumin-smart-panel/commit/a218710befba646dbe8dbc9a789524b2fa5854ec))
* **image:** keep the mirror guard ruff-clean ([201bbbd](https://github.com/HolyBitsLLC/ha-lumin-smart-panel/commit/201bbbd4d409dd2e57e790605b06b6447a3c1193))
* **image:** keep the mirror guard runnable on the self-hosted python3 ([35b86ea](https://github.com/HolyBitsLLC/ha-lumin-smart-panel/commit/35b86ead966cf9f92e708be50bf7fa43e58baedc))
* use SelectSelector for panel selection form ([18a336c](https://github.com/HolyBitsLLC/ha-lumin-smart-panel/commit/18a336c23f0b0c9571c7151f6a08176b2d871f43))
* use TextSelector multiline for token_data field ([8d84ea4](https://github.com/HolyBitsLLC/ha-lumin-smart-panel/commit/8d84ea439cb18a3da0d3e86c9384d65677d47024))
