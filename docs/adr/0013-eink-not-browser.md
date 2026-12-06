# 13. The first real display is e-ink, not a browser

Status: Accepted

## Context

The target is a Pi Zero, which has too little memory for Chromium.

## Decision

`display = "eink"` drives a Waveshare 2.13" e-Paper HAT V4 (250x122, black and white). It redraws only when the picture changes, with a full ghost-clearing refresh every 60 updates. `display = "eink_preview"` writes the same picture to `eink_preview.png` for work on a PC.

## Consequences

The web kiosk display is on hold.
