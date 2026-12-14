# Quick start

[Home](../README.md) | [Usage](usage.md) | [Installation](installation.md)

If you have not built an engine yet, follow [installation](installation.md). You can start without any physical modem.

## First call: two software modems

```sh
./lab run dmodem dmodem --mode v34 --size 4K
```

This starts the answerer and caller over local SIP, negotiates a connection,
sends deterministic bytes, verifies the echo and closes the call.
Read the final summary and bundle path. A failed handshake is still a useful
result. Try another pair from `./lab capabilities`.

## First physical call

Set the serial port, ATA and SIP route using
[physical modem setup](physical-modems.md), then:

```sh
./lab serial probe courier
./lab run courier dmodem --mode v90 --size 64K
```

Replace courier with your configured modem. The physical modem dials the
backend's configured extension.

## Operate a modem manually

```sh
./lab console dmodem --mode v34
```

Type native AT commands yourself. For a listening console, add
`--listen --rings 1`. For external applications, use `--external`
and the printed PTY path. See [interactive services](services.md).

For further calls and result interpretation, use [usage](usage.md).
