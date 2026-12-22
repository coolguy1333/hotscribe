# Changelog

## [1.6.1](https://github.com/coolguy1333/hotscribe/compare/v1.6.0...v1.6.1) (2026-12-22)


### Bug Fixes

* a quick tap stops at once instead of recording the start of the next press ([5738dbf](https://github.com/coolguy1333/hotscribe/commit/5738dbf6f2201d9cb97ac79d93753b3d3d7dcb27))
* a quick tap stops at once instead of recording the start of the next press ([f93c055](https://github.com/coolguy1333/hotscribe/commit/f93c0550dcf729bb24b6415e3482a578a3d68426))

## [1.6.0](https://github.com/coolguy1333/hotscribe/compare/v1.5.2...v1.6.0) (2026-12-21)


### Features

* build whisper-server once and offer it as a download ([ac066ec](https://github.com/coolguy1333/hotscribe/commit/ac066ec318552280e3523b2462d2fc7495239bcb))
* build whisper-server once per version and offer it as a download ([3ff110f](https://github.com/coolguy1333/hotscribe/commit/3ff110f6e17983ffe20e39626751621c10508581))
* mute every app recording a mic while dictating, games included ([a0997de](https://github.com/coolguy1333/hotscribe/commit/a0997dee5cbd41202536086ee519e20bdfe60058))
* mute every app recording a mic while dictating, games included ([0bdcc32](https://github.com/coolguy1333/hotscribe/commit/0bdcc32dd0c42e70a6359b4daccb8674f423d5ea))


### Bug Fixes

* drop an unused variable and document --prebuilt ([4b3f105](https://github.com/coolguy1333/hotscribe/commit/4b3f105a700043d2c8cdd3117a7e0c82290d5f65))

## [1.5.2](https://github.com/coolguy1333/hotscribe/compare/v1.5.1...v1.5.2) (2026-12-15)


### Bug Fixes

* remove owner-specific setup details ([c259469](https://github.com/coolguy1333/hotscribe/commit/c2594692c16aee695c4c0a881f584402e487ff26))
* remove owner-specific setup details ([9aa5682](https://github.com/coolguy1333/hotscribe/commit/9aa5682cf374e489859326b7fa41ba50c004912e))

## [1.5.1](https://github.com/coolguy1333/hotscribe/compare/v1.5.0...v1.5.1) (2026-12-14)


### Bug Fixes

* replace personal email with routing address ([6488891](https://github.com/coolguy1333/hotscribe/commit/6488891654e297ee2198fc6b4cf776c880cf135d))
* replace personal email with routing address ([a1024a5](https://github.com/coolguy1333/hotscribe/commit/a1024a5a7c622fe090a3d98c7da5379c4701c5ed))

## [1.5.0](https://github.com/coolguy1333/hotscribe/compare/v1.4.1...v1.5.0) (2026-12-14)


### Features

* add a tray icon and a settings window ([7a9713f](https://github.com/coolguy1333/hotscribe/commit/7a9713fdbe11c5d1ea049c67b166bf197ecb764b))


### Bug Fixes

* don't crash on an unparsable HOTSCRIBE_TYPE_CMD and reject unusable ports ([4d17015](https://github.com/coolguy1333/hotscribe/commit/4d170151517ce128861af9bb297d2bda1b954af8))
* reject ports out of range, zero threads and bad model names in hotscribe-server ([c913339](https://github.com/coolguy1333/hotscribe/commit/c9133396bd500a3ced9ebe0c05ae3a9bc1cb67ea))
* tear Qt down before exit and draw tray icons without qt6-svg ([40e622f](https://github.com/coolguy1333/hotscribe/commit/40e622fb3f80d9f70cca1669b953a15bddd95df0))

## [1.4.1](https://github.com/coolguy1333/hotscribe/compare/v1.4.0...v1.4.1) (2026-12-05)


### Bug Fixes

* harden the whisper-server connection, unmuting and model downloads ([e4a4edc](https://github.com/coolguy1333/hotscribe/commit/e4a4edc654159cba159eefa5d6c2387b966773cf))
* only send audio to a whisper-server owned by our own user ([2af3bc7](https://github.com/coolguy1333/hotscribe/commit/2af3bc7e298738f6e625c2fe6e068b10be4252de))
* verify model downloads and harden the typing and server defaults ([1444d29](https://github.com/coolguy1333/hotscribe/commit/1444d2943500424b6d6d5f4d665e97f93ed5ecc5))

## [1.4.0](https://github.com/coolguy1333/hotscribe/compare/v1.3.1...v1.4.0) (2026-12-05)


### Features

* adapt the speech threshold to background noise ([1b52905](https://github.com/coolguy1333/hotscribe/commit/1b529053063f223db7033a94340c4bb81a2d1bc7))
* adapt the speech threshold to background noise ([9a3b48a](https://github.com/coolguy1333/hotscribe/commit/9a3b48a65cf79ace5142a9bde0c47b2c2fb0bb0b))

## [1.3.1](https://github.com/coolguy1333/hotscribe/compare/v1.3.0...v1.3.1) (2026-12-05)


### Bug Fixes

* type curly quotes, dashes and accents; never press Enter on "\n" ([2ff4eb2](https://github.com/coolguy1333/hotscribe/commit/2ff4eb2d31de235679d0c43a87044c54bafc15d4))
* type curly quotes, dashes and accents; never press Enter on backslash-n ([c0743da](https://github.com/coolguy1333/hotscribe/commit/c0743dac41a9cb13be66556483c54e267adc9321))

## [1.3.0](https://github.com/coolguy1333/hotscribe/compare/v1.2.3...v1.3.0) (2026-12-05)


### Features

* tidy dictated text (HOTSCRIBE_CLEAN) ([e31c3f9](https://github.com/coolguy1333/hotscribe/commit/e31c3f996f1d274658f19a69bf704621ed39be8c))


### Bug Fixes

* keep mixer feeds unmuted and log audio levels per press ([acb1d5c](https://github.com/coolguy1333/hotscribe/commit/acb1d5cea22bdfa4b5cbdeb496fd0a8abb48e732))
* reliable dictation from the hardware mic, text cleanup, level logging ([a3d9ee4](https://github.com/coolguy1333/hotscribe/commit/a3d9ee42ecc9af665731dbbaadd50d882b4331e3))

## [1.2.3](https://github.com/coolguy1333/hotscribe/compare/v1.2.2...v1.2.3) (2026-12-01)


### Bug Fixes

* never leave a key held down when dictation stops ([ca88ee4](https://github.com/coolguy1333/hotscribe/commit/ca88ee4ba2ddf23714931662348b35e1d4883ae3))
* stop dropping and garbling words between phrases ([b2b4faa](https://github.com/coolguy1333/hotscribe/commit/b2b4faac9676b8105ddb4072b00d359d65f54074))
* stop dropping and garbling words; never leave a key held ([f6f2770](https://github.com/coolguy1333/hotscribe/commit/f6f2770b8e78704c0b94adf19a67c3556e3d58fd))

## [1.2.2](https://github.com/coolguy1333/hotscribe/compare/v1.2.1...v1.2.2) (2026-11-30)


### Bug Fixes

* mute apps that target the mic but fell back to another source ([164165b](https://github.com/coolguy1333/hotscribe/commit/164165be89f8e684b1319bf0f60cddf8f78bd3e9))
* mute apps that target the mic but fell back to another source ([8d16020](https://github.com/coolguy1333/hotscribe/commit/8d16020128fc1eaf200e73a62180ba2b9b93c031))

## [1.2.1](https://github.com/coolguy1333/hotscribe/compare/v1.2.0...v1.2.1) (2026-11-30)


### Bug Fixes

* point repo links at coolguy1333/hotscribe ([e484a3a](https://github.com/coolguy1333/hotscribe/commit/e484a3ae4e7fe58864fa19f20cbfecfa4c6db651))
* point repo links at coolguy1333/hotscribe ([ce2e09e](https://github.com/coolguy1333/hotscribe/commit/ce2e09eb459cc328febdfc7a293522bc70c3517e))

## [1.2.0](https://github.com/coolguy1333/g4-dictate/compare/v1.1.0...v1.2.0) (2026-11-30)


### Features

* attach Linux release tarball and Arch PKGBUILD to releases ([c80d8dd](https://github.com/coolguy1333/g4-dictate/commit/c80d8dd6b35f3dcd9818ce08055145f1f861f6a6))

## [1.1.0](https://github.com/coolguy1333/g4-dictate/compare/v1.0.0...v1.1.0) (2026-11-30)


### Features

* work on any Linux setup and rename to hotscribe ([ca44f70](https://github.com/coolguy1333/g4-dictate/commit/ca44f70fac3ec618cc53b1ae9ecf3c2aa0a7edd3))
* work on any Linux setup and rename to hotscribe ([a80d73c](https://github.com/coolguy1333/g4-dictate/commit/a80d73c2e6399731ba4392e5b4ae713e76bcf21e))
