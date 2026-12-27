#pragma once
/*
  web_ui.h — Warm Analog Hardware (Teenage Engineering / Braun) Ground Station
  =============================================================================
  Served directly from Flash on http://192.168.4.1/ (zero external assets required).
  - Dual themes: Matte Stone Cream ([data-theme="light"], default) &
    TX-6 Charcoal Field Edition ([data-theme="dark"]).
  - Tactile physical keycaps, recessed OLED/LCD phosphor telemetry strip,
    interactive 31x7 LED dot-matrix canvas (~12fps, visibility/reduced-motion aware),
    inset 6px hardware LEDs, mixing-console fader slider, perforated grille &
    corner tick marks.
  - Preserves 100% of WebSocket (ws://192.168.4.1:81), HTTP fallback,
    offline Vector Radar WP planning, 5-min Idle Auto-RTH failsafe shield,
    and mobile multi-guard touch-release protection.
*/

#include <Arduino.h>

static const char SWAMN_INDEX_HTML[] PROGMEM = R"SWAMN_HTML(<!DOCTYPE html>
<html lang="en" data-theme="light">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1.0,maximum-scale=1.0,user-scalable=no,viewport-fit=cover">
<meta name="mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-capable" content="yes">
<meta name="theme-color" id="meta-theme" content="#ECEAE4">
<title>SWAMN · AL-01 Ground Station</title>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=IBM+Plex+Mono:wght@500;600;700&family=Space+Grotesk:wght@500;600;700&display=swap" media="print" onload="this.media='all'">
<link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css" media="print" onload="this.media='all'" onerror="this.onerror=null;this.href='https://cdn.jsdelivr.net/npm/leaflet@1.9.4/dist/leaflet.css';">
<script async src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js" onload="window.onLeafletReady&&onLeafletReady()" onerror="this.onerror=null;var s=document.createElement('script');s.async=true;s.src='https://cdn.jsdelivr.net/npm/leaflet@1.9.4/dist/leaflet.js';s.onload=function(){window.onLeafletReady&&onLeafletReady();};s.onerror=function(){window.LEAFLET_FAILED=true;};document.head.appendChild(s);"></script>
<style>
/* ── Color System: Matte Stone Cream (Default) ───────────────────── */
:root, [data-theme="light"]{
  --bg:#ECEAE4;--panel:#F4F2ED;--well:#DFDCD4;
  --border:#C9C5BA;--border-hi:#A8A397;
  --ink:#181816;--ink2:#58554E;--ink3:#858178;
  --accent:#F2541B;--accent-hi:#FF652C;--accent-dn:#D94412;--accent-lip:#B53609;
  --accent-soft:rgba(242,84,27,0.12);
  --key:#F6F4EF;--key-hi:#FFFFFF;--key-lip:#B8B3A6;--key-spec:rgba(255,255,255,0.85);
  --lcd:#1B1E1A;--lcd-b:#333731;--sage:#B7D3A8;--sage-dim:#6C7D63;
  --sage-off:rgba(183,211,168,0.11);--sage-glow:0 0 6px rgba(183,211,168,0.45);
  --led-g:#2E9B52;--led-a:#E08A0D;--led-r:#D63A2E;
  --grain:rgba(0,0,0,0.018);--grille:rgba(24,24,22,0.14);
  --shadow-panel:0 1px 0 rgba(255,255,255,0.65) inset,0 1px 3px rgba(24,24,22,0.06);
  --well-inset:inset 0 1px 3px rgba(24,24,22,0.12);
  --lcd-inset:inset 0 2px 6px rgba(0,0,0,0.48);
  --ok-txt:#1D6F39;--warn-txt:#9A5D06;--bad-txt:#A6241B;
  --ok-bg:rgba(46,155,82,0.14);--warn-bg:rgba(224,138,13,0.16);--bad-bg:rgba(214,58,46,0.14);
  --r-bg1:#1E221D;--r-bg2:#151814;
  --font-ui:'Space Grotesk',-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;
  --font-mono:'IBM Plex Mono',ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;
  --spring:cubic-bezier(0.22,1.28,0.36,1);
}
/* ── Color System: TX-6 Charcoal Field Edition (Dark) ────────────── */
[data-theme="dark"]{
  --bg:#1C1C1A;--panel:#242421;--well:#141412;
  --border:#383833;--border-hi:#505049;
  --ink:#F2F0EA;--ink2:#ABA89E;--ink3:#79766D;
  --accent:#F2541B;--accent-hi:#FF652C;--accent-dn:#D94412;--accent-lip:#8E2806;
  --accent-soft:rgba(242,84,27,0.16);
  --key:#2C2C28;--key-hi:#363631;--key-lip:#0F0F0D;--key-spec:rgba(255,255,255,0.09);
  --lcd:#0F120E;--lcd-b:#2D322B;--sage:#B7D3A8;--sage-dim:#6C7D63;
  --sage-off:rgba(183,211,168,0.11);--sage-glow:0 0 7px rgba(183,211,168,0.52);
  --led-g:#36B863;--led-a:#F09A19;--led-r:#E6493C;
  --grain:rgba(255,255,255,0.022);--grille:rgba(242,240,234,0.12);
  --shadow-panel:0 1px 0 rgba(255,255,255,0.05) inset,0 2px 6px rgba(0,0,0,0.32);
  --well-inset:inset 0 1px 4px rgba(0,0,0,0.5);
  --lcd-inset:inset 0 2px 8px rgba(0,0,0,0.75);
  --ok-txt:#6CD98E;--warn-txt:#F4B64D;--bad-txt:#F27E74;
  --ok-bg:rgba(46,155,82,0.20);--warn-bg:rgba(224,138,13,0.20);--bad-bg:rgba(214,58,46,0.22);
  --r-bg1:#121611;--r-bg2:#0B0E0A;
}

*{box-sizing:border-box;margin:0;padding:0;-webkit-tap-highlight-color:transparent;-webkit-touch-callout:none;user-select:none;-webkit-user-select:none;}
input,select,textarea{user-select:text;-webkit-user-select:text;}
html,body{
  background-color:var(--bg);
  background-image:radial-gradient(var(--grain) 1px,transparent 1px);
  background-size:4px 4px;
  color:var(--ink);
  font-family:var(--font-ui);
  width:100%;height:100%;height:100dvh;
  overflow:hidden;touch-action:manipulation;
  display:flex;flex-direction:column;
  letter-spacing:-0.01em;
}

/* ── Shared Hardware Micro-Labels & Textures ─────────────────────── */
.mono{font-family:var(--font-mono);font-variant-numeric:tabular-nums;}
.mod-hd{
  display:flex;align-items:center;justify-content:space-between;gap:4px;
  font-family:var(--font-mono);font-size:9px;font-weight:700;
  letter-spacing:0.12em;text-transform:uppercase;color:var(--ink3);
  padding-bottom:4px;border-bottom:1px solid var(--border);
  flex-shrink:0;
}
.mod-hd .num{color:var(--accent);font-weight:700;}
.grille{
  height:10px;width:100%;flex-shrink:0;border-radius:3px;
  background-image:radial-gradient(var(--grille) 1px,transparent 1.1px);
  background-size:5px 5px;
  background-position:1px 1px;
  opacity:0.9;
}

/* ── Top Titlebar / Header ───────────────────────────────────────── */
header{
  background:var(--panel);
  border-bottom:1px solid var(--border-hi);
  padding:5px 8px;
  display:flex;align-items:center;justify-content:space-between;gap:6px;
  flex-shrink:0;
  box-shadow:0 1px 0 rgba(255,255,255,0.08) inset,0 2px 6px rgba(0,0,0,0.06);
  z-index:20;
}
.brand{display:flex;align-items:center;gap:6px;min-width:0;}
.logo-mark{width:22px;height:22px;flex-shrink:0;color:var(--ink);}
.brand-txt{display:flex;flex-direction:column;line-height:1;}
.brand-name{font-weight:700;font-size:13px;letter-spacing:0.06em;color:var(--ink);}
.brand-unit{font-family:var(--font-mono);font-size:7.5px;font-weight:600;letter-spacing:0.14em;color:var(--ink3);margin-top:2px;}

/* ── Physical Keycap Button Base ─────────────────────────────────── */
.keycap, .btn-xs, .spdb, .qb, .nb, .fab, .btn-dp{
  background:var(--key);
  border:1px solid var(--border-hi);
  color:var(--ink);
  box-shadow:inset 0 1px 0 var(--key-spec),0 2px 0 var(--key-lip);
  transition:transform 0.07s ease,box-shadow 0.07s ease,background-color 0.08s ease,border-color 0.08s ease;
  cursor:pointer;
}
.keycap:hover, .btn-xs:hover, .spdb:hover, .qb:hover, .nb:hover, .fab:hover, .btn-dp:hover{
  background:var(--key-hi);
}
.keycap:active, .btn-xs:active, .spdb:active, .qb:active, .nb:active, .fab:active, .btn-dp:active, .btn-dp.pressed{
  transform:translateY(2px);
  box-shadow:inset 0 1px 0 var(--key-spec),0 0 0 var(--key-lip);
}

.badge{
  font-family:var(--font-mono);font-size:8.5px;font-weight:700;
  letter-spacing:0.1em;text-transform:uppercase;
  padding:3px 6px;border-radius:4px;
  background:var(--accent-soft);color:var(--accent);
  border:1px solid rgba(242,84,27,0.45);
  box-shadow:0 1px 0 rgba(242,84,27,0.18);
  cursor:pointer;white-space:nowrap;
}
.badge:active{transform:translateY(1px);}
.btn-xs{
  font-family:var(--font-mono);font-size:9px;font-weight:700;
  letter-spacing:0.08em;text-transform:uppercase;
  padding:3px 7px;border-radius:4px;
}
.btn-xs.act{border-color:var(--accent);color:var(--accent);}
.btn-theme{min-width:28px;text-align:center;font-size:11px;padding:2px 6px;line-height:1.25;}

/* ── Segmented Tab Switch with Sliding Mechanical Indicator ──────── */
.sw-grp{
  position:relative;display:grid;grid-template-columns:repeat(3,1fr);
  background:var(--well);border:1px solid var(--border);
  border-radius:6px;padding:2px;gap:2px;
  box-shadow:var(--well-inset);
}
.sw-ind{
  position:absolute;top:2px;left:2px;bottom:2px;width:calc((100% - 4px)/3);
  border-radius:4px;background:var(--key-hi);
  border:1px solid var(--border-hi);
  box-shadow:inset 0 1px 0 var(--key-spec),0 1px 2px rgba(0,0,0,0.14);
  transition:transform 0.24s var(--spring);
  pointer-events:none;z-index:0;
}
.sw{
  position:relative;z-index:1;background:transparent;border:none;
  color:var(--ink2);font-family:var(--font-mono);font-size:9px;font-weight:700;
  letter-spacing:0.1em;text-transform:uppercase;
  padding:4px 8px;border-radius:4px;cursor:pointer;white-space:nowrap;
  transition:color 0.14s ease;
}
.sw.active{color:var(--ink);}

/* ── Status LED Pills (6px Inset Circular Lamps) ─────────────────── */
.pills{display:flex;gap:4px;align-items:center;flex-wrap:wrap;}
.pill{
  display:inline-flex;align-items:center;gap:4px;
  font-family:var(--font-mono);font-size:8.5px;font-weight:700;
  letter-spacing:0.09em;text-transform:uppercase;
  font-variant-numeric:tabular-nums;
  padding:3px 6px;border-radius:4px;
  background:var(--well);color:var(--ink3);
  border:1px solid var(--border);
  box-shadow:var(--well-inset);
  white-space:nowrap;
}
.pill::before{
  content:'';width:6px;height:6px;border-radius:50%;flex-shrink:0;
  background:var(--border-hi);
  box-shadow:inset 0 1px 1px rgba(0,0,0,0.35);
  transition:background-color 0.18s ease,box-shadow 0.18s ease;
}
.pill.on{color:var(--ink);border-color:rgba(46,155,82,0.45);}
.pill.on::before{background:var(--led-g);box-shadow:0 0 6px var(--led-g),inset 0 -1px 1px rgba(0,0,0,0.2);}
.pill.info{color:var(--ink);border-color:var(--border-hi);}
.pill.info::before{background:var(--accent);box-shadow:0 0 5px rgba(242,84,27,0.65);}
.pill.warn{color:var(--warn-txt);border-color:rgba(224,138,13,0.55);background:var(--warn-bg);}
.pill.warn::before{background:var(--led-a);box-shadow:0 0 6px var(--led-a);}
.pill.bad{color:var(--bad-txt);border-color:rgba(214,58,46,0.55);background:var(--bad-bg);}
.pill.bad::before{background:var(--led-r);box-shadow:0 0 6px var(--led-r);}
.pill.pulse{color:#FFFBF7;background:var(--accent);border-color:var(--accent-lip);animation:ledPulse 1.05s infinite;}
.pill.pulse::before{background:#FFFBF7;box-shadow:0 0 6px #fff;}
@keyframes ledPulse{0%,100%{box-shadow:0 0 0 0 rgba(242,84,27,0.55);}50%{box-shadow:0 0 0 5px rgba(242,84,27,0);}}

/* ── Main Shell Grid ─────────────────────────────────────────────── */
.gs-body{flex:1;min-height:0;width:100%;}
.panel-card{
  background:var(--panel);
  border:1px solid var(--border);
  border-radius:8px;
  padding:8px;
  display:flex;flex-direction:column;justify-content:space-between;gap:6px;
  overflow:hidden;
  box-shadow:var(--shadow-panel);
}

/* ── Sub-Switch (Joystick / D-Pad) ───────────────────────────────── */
.sub-sw{
  position:relative;display:grid;grid-template-columns:1fr 1fr;
  background:var(--well);border:1px solid var(--border);
  border-radius:5px;padding:2px;gap:2px;
  box-shadow:var(--well-inset);
}
.sub-ind{
  position:absolute;top:2px;left:2px;bottom:2px;width:calc((100% - 4px)/2);
  border-radius:3px;background:var(--key-hi);border:1px solid var(--border-hi);
  box-shadow:inset 0 1px 0 var(--key-spec),0 1px 2px rgba(0,0,0,0.12);
  transition:transform 0.22s var(--spring);pointer-events:none;z-index:0;
}
.sub-b{
  position:relative;z-index:1;background:transparent;border:none;
  color:var(--ink2);font-family:var(--font-mono);font-size:8.5px;font-weight:700;
  letter-spacing:0.1em;text-transform:uppercase;
  padding:5px 2px;border-radius:3px;cursor:pointer;
}
.sub-b.active{color:var(--ink);}

/* ── Tactile Joystick Well ───────────────────────────────────────── */
.joy-wrap{flex:1;display:flex;align-items:center;justify-content:center;min-height:112px;}
.joy-base{
  width:130px;height:130px;border-radius:50%;
  background:var(--well);
  border:1.5px solid var(--border-hi);
  position:relative;touch-action:none;
  box-shadow:var(--well-inset),0 1px 0 var(--key-spec);
}
.joy-base::before{
  content:'';position:absolute;inset:12px;border-radius:50%;
  border:1px dashed var(--border-hi);pointer-events:none;opacity:0.75;
}
.joy-base::after{
  content:'+';position:absolute;left:50%;top:50%;transform:translate(-50%,-50%);
  font-family:var(--font-mono);font-size:14px;color:var(--ink3);opacity:0.45;pointer-events:none;
}
.joy-knob{
  width:46px;height:46px;border-radius:50%;
  background:radial-gradient(circle at 35% 30%,var(--accent-hi) 0%,var(--accent) 68%,var(--accent-dn) 100%);
  border:1.5px solid var(--accent-lip);
  position:absolute;left:50%;top:50%;transform:translate(-50%,-50%);
  box-shadow:inset 0 2px 3px rgba(255,255,255,0.35),0 3px 0 var(--accent-lip),0 5px 10px rgba(0,0,0,0.28);
  pointer-events:none;
}
.joy-knob::after{
  content:'';position:absolute;inset:11px;border-radius:50%;
  border:1px solid rgba(255,251,247,0.35);
}

/* ── Tactile Keycap D-Pad ────────────────────────────────────────── */
.dpad-wrap{flex:1;display:none;flex-direction:column;align-items:center;justify-content:center;gap:5px;}
.dpad-row{display:flex;gap:5px;}
.btn-dp{
  width:46px;height:40px;border-radius:6px;
  font-family:var(--font-mono);font-size:12px;font-weight:700;
  display:flex;flex-direction:column;align-items:center;justify-content:center;
  touch-action:none;line-height:1.05;
}
.btn-dp span{font-size:7px;letter-spacing:0.1em;color:var(--ink3);margin-top:1px;}
.btn-dp.pressed,.btn-dp:active{background:var(--accent);border-color:var(--accent-lip);color:#FFFBF7;}
.btn-dp.pressed span,.btn-dp:active span{color:#FFFBF7;}
.btn-dp.stop{background:var(--accent);border-color:var(--accent-lip);color:#FFFBF7;box-shadow:inset 0 1px 0 rgba(255,255,255,0.35),0 2px 0 var(--accent-lip);}
.btn-dp.stop:hover{background:var(--accent-hi);}
.btn-dp.stop:active{box-shadow:0 0 0 var(--accent-lip);}

/* ── Recessed OLED/LCD Thruster Readout ──────────────────────────── */
.lcd-strip{
  background:var(--lcd);
  border:1px solid var(--lcd-b);
  border-radius:5px;
  padding:5px 7px;
  box-shadow:var(--lcd-inset);
  position:relative;overflow:hidden;
  background-image:
    repeating-linear-gradient(0deg,rgba(0,0,0,0.16) 0px,rgba(0,0,0,0.16) 1px,transparent 1px,transparent 2px),
    radial-gradient(rgba(183,211,168,0.06) 1px,transparent 1px);
  background-size:100% 2px,3px 3px;
}
.meters{display:grid;grid-template-columns:1fr 1fr;gap:6px;}
.mbox{display:flex;flex-direction:column;gap:2px;}
.mbox-top{
  display:flex;justify-content:space-between;align-items:baseline;
  font-family:var(--font-mono);font-size:8px;letter-spacing:0.1em;color:var(--sage-dim);
}
.mval{
  color:var(--sage);font-weight:700;font-size:11px;
  font-family:var(--font-mono);font-variant-numeric:tabular-nums;
  text-shadow:var(--sage-glow);
}
.mbar{height:3px;border-radius:1px;background:var(--sage-off);overflow:hidden;}
.mbar-f{height:100%;width:0%;background:var(--sage);box-shadow:var(--sage-glow);transition:width 0.1s linear;}

/* ── Center Work Bay with Corner Tick Marks ──────────────────────── */
.vp-panel{
  position:relative;background:var(--panel);
  border:1px solid var(--border-hi);
  border-radius:8px;overflow:hidden;
  min-height:180px;display:flex;flex-direction:column;
  box-shadow:var(--shadow-panel);
}
.vp-hd{padding:5px 8px;border-bottom:1px solid var(--border);background:var(--panel);}
.vp-stage{position:relative;flex:1;min-height:180px;background:var(--lcd);}
.ctick{position:absolute;width:10px;height:10px;pointer-events:none;z-index:540;border-color:var(--accent);border-style:solid;border-width:0;opacity:0.85;}
.ctick.tl{top:3px;left:3px;border-top-width:1.5px;border-left-width:1.5px;}
.ctick.tr{top:3px;right:3px;border-top-width:1.5px;border-right-width:1.5px;}
.ctick.bl{bottom:3px;left:3px;border-bottom-width:1.5px;border-left-width:1.5px;}
.ctick.br{bottom:3px;right:3px;border-bottom-width:1.5px;border-right-width:1.5px;}

.vp-box{position:absolute;inset:0;width:100%;height:100%;}
#radar-canvas,#leaflet-map{width:100%;height:100%;}
#radar-canvas{display:block;background:radial-gradient(circle,var(--r-bg1) 0%,var(--r-bg2) 92%);touch-action:none;}
#leaflet-map{display:none;background:var(--well);}

/* ── Recessed OLED/LCD HUD Telemetry Strip ───────────────────────── */
.hud-ov{
  position:absolute;top:8px;left:8px;z-index:500;pointer-events:none;
  display:flex;flex-wrap:wrap;align-items:center;gap:0;
  max-width:calc(100% - 54px);
  background:rgba(20,24,19,0.92);
  border:1px solid var(--lcd-b);
  border-radius:5px;
  box-shadow:var(--lcd-inset),0 2px 8px rgba(0,0,0,0.35);
  background-image:
    repeating-linear-gradient(0deg,rgba(0,0,0,0.18) 0px,rgba(0,0,0,0.18) 1px,transparent 1px,transparent 2px),
    radial-gradient(rgba(183,211,168,0.065) 1px,transparent 1px);
  background-size:100% 2px,3px 3px;
  overflow:hidden;
}
.htag{
  padding:3px 7px;display:flex;flex-direction:column;min-width:46px;
  border-right:1px solid rgba(183,211,168,0.14);
}
.htag:last-of-type{border-right:none;}
.hlbl{font-family:var(--font-mono);font-size:6.5px;font-weight:700;color:var(--sage-dim);letter-spacing:0.14em;text-transform:uppercase;}
.hval{font-family:var(--font-mono);font-size:10.5px;font-weight:700;color:var(--sage);font-variant-numeric:tabular-nums;text-shadow:var(--sage-glow);white-space:nowrap;}
.sig-meter{
  display:flex;align-items:flex-end;gap:2px;height:14px;padding:0 7px;
  border-left:1px solid rgba(183,211,168,0.14);
}
.sig-meter i{display:block;width:2.5px;background:var(--sage);border-radius:1px;box-shadow:var(--sage-glow);animation:sigBar 1.6s ease-in-out infinite;}
.sig-meter i:nth-child(1){height:35%;animation-delay:0s;}
.sig-meter i:nth-child(2){height:65%;animation-delay:0.25s;}
.sig-meter i:nth-child(3){height:90%;animation-delay:0.5s;}
.sig-meter i:nth-child(4){height:50%;animation-delay:0.75s;background:var(--accent);box-shadow:0 0 5px rgba(242,84,27,0.7);}
@keyframes sigBar{0%,100%{transform:scaleY(0.55);opacity:0.7;}50%{transform:scaleY(1);opacity:1;}}

/* ── Viewport Keycap FABs ────────────────────────────────────────── */
.fabs{position:absolute;top:8px;right:8px;display:flex;flex-direction:column;gap:5px;z-index:500;}
.fab{
  width:32px;height:32px;border-radius:6px;
  font-family:var(--font-mono);font-size:12px;font-weight:700;
  display:flex;align-items:center;justify-content:center;
}
.fab.on{background:var(--accent);border-color:var(--accent-lip);color:#FFFBF7;box-shadow:inset 0 1px 0 rgba(255,255,255,0.35),0 2px 0 var(--accent-lip);}

/* ── Failsafe Alert Strip ────────────────────────────────────────── */
.fs-banner{
  flex-shrink:0;background:var(--led-a);color:#181816;
  border-bottom:1px solid rgba(0,0,0,0.22);
  padding:5px 9px;display:none;align-items:center;justify-content:space-between;gap:6px;
  font-family:var(--font-mono);font-size:9.5px;font-weight:700;letter-spacing:0.08em;text-transform:uppercase;
}
.fs-banner.rth{background:var(--accent);color:#FFFBF7;}
.fs-banner.crit{background:var(--led-r);color:#FFFBF7;}

/* ── Waypoint Quick Bar / Inspector / Toast ──────────────────────── */
.wp-quick{
  position:absolute;left:8px;right:8px;bottom:8px;z-index:520;
  background:var(--panel);border:1px solid var(--accent);border-radius:6px;
  padding:5px 8px;display:none;align-items:center;justify-content:space-between;gap:6px;flex-wrap:wrap;
  box-shadow:0 4px 14px rgba(0,0,0,0.28);
}
.wp-inspect{
  position:absolute;left:8px;bottom:52px;z-index:530;
  background:var(--panel);border:1px solid var(--border-hi);border-radius:6px;
  padding:7px 9px;display:none;flex-direction:column;gap:5px;
  min-width:215px;max-width:calc(100% - 16px);
  box-shadow:0 6px 20px rgba(0,0,0,0.32);
}
.toast{
  position:absolute;left:50%;bottom:54px;transform:translateX(-50%);z-index:700;
  background:var(--lcd);border:1px solid var(--accent);color:var(--sage);
  font-family:var(--font-mono);font-size:10px;font-weight:600;letter-spacing:0.06em;
  padding:6px 12px;border-radius:5px;display:none;white-space:nowrap;
  box-shadow:0 4px 16px rgba(0,0,0,0.42);pointer-events:none;
  text-shadow:var(--sage-glow);
}

/* ── Interactive 31x7 LED Dot-Matrix Canvas ──────────────────────── */
.matrix-wrap{
  background:var(--lcd);border:1px solid var(--lcd-b);
  border-radius:5px;padding:5px;cursor:pointer;
  box-shadow:var(--lcd-inset);
  position:relative;flex-shrink:0;
}
.matrix-wrap canvas{display:block;width:100%;height:auto;aspect-ratio:31/7;}
.matrix-meta{
  display:flex;justify-content:space-between;align-items:center;
  font-family:var(--font-mono);font-size:7px;letter-spacing:0.12em;
  color:var(--sage-dim);margin-top:3px;text-transform:uppercase;
}
.matrix-meta b{color:var(--accent);}

/* ── Right Panel Actions ─────────────────────────────────────────── */
.btn-em{
  background:var(--accent);
  border:1px solid var(--accent-lip);
  color:#FFFBF7;
  font-family:var(--font-mono);font-size:12px;font-weight:700;
  padding:11px 6px;border-radius:6px;cursor:pointer;
  letter-spacing:0.14em;text-transform:uppercase;
  box-shadow:inset 0 1px 0 rgba(255,255,255,0.38),0 3px 0 var(--accent-lip),0 4px 10px rgba(242,84,27,0.22);
  transition:transform 0.07s ease,box-shadow 0.07s ease,background-color 0.08s ease;
}
.btn-em:hover{background:var(--accent-hi);}
.btn-em:active{transform:translateY(3px);background:var(--accent-dn);box-shadow:0 0 0 var(--accent-lip);}

.sbar{display:flex;flex-direction:column;gap:4px;}
.stitle{
  font-family:var(--font-mono);font-size:8px;font-weight:700;
  letter-spacing:0.12em;text-transform:uppercase;color:var(--ink3);
  display:flex;justify-content:space-between;align-items:center;
}
.stitle b{color:var(--accent);font-variant-numeric:tabular-nums;}
.sbtns{display:grid;grid-template-columns:repeat(4,1fr);gap:3px;}
.spdb{
  padding:5px 0;font-family:var(--font-mono);font-size:8.5px;font-weight:700;
  border-radius:4px;color:var(--ink2);font-variant-numeric:tabular-nums;
}
.spdb.active{
  background:var(--accent);border-color:var(--accent-lip);color:#FFFBF7;
  box-shadow:inset 0 1px 0 rgba(255,255,255,0.3),0 2px 0 var(--accent-lip);
}
.qgrid{display:grid;grid-template-columns:1fr 1fr;gap:5px;}
.qb{
  padding:6px 2px;font-family:var(--font-mono);font-size:8.5px;font-weight:700;
  letter-spacing:0.06em;border-radius:5px;text-align:center;
}
.qb.rth{border-color:rgba(242,84,27,0.55);color:var(--accent);}
.qb.on{background:var(--ok-bg);border-color:var(--led-g);color:var(--ok-txt);}
.qb.warn{background:var(--warn-bg);border-color:var(--led-a);color:var(--warn-txt);}

/* ── Mission & Nav Secondary Views ───────────────────────────────── */
#mission-viewport,#nav-viewport{
  overflow-y:auto;padding:8px;background:var(--bg);
  background-image:radial-gradient(var(--grain) 1px,transparent 1px);
  background-size:4px 4px;
  display:none;-webkit-overflow-scrolling:touch;
}
.nav-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(248px,1fr));gap:8px;}
.ncard{
  background:var(--panel);border:1px solid var(--border);
  border-radius:7px;padding:9px;
  display:flex;flex-direction:column;gap:6px;
  box-shadow:var(--shadow-panel);
}
.ncard h4{
  font-family:var(--font-mono);font-size:9.5px;font-weight:700;
  color:var(--ink);letter-spacing:0.1em;text-transform:uppercase;
  display:flex;justify-content:space-between;align-items:center;
  padding-bottom:5px;border-bottom:1px solid var(--border);
}
.ncard h4 .mnum{color:var(--accent);}
.nrow{display:flex;gap:5px;align-items:center;flex-wrap:wrap;}
.nb{
  padding:5px 8px;font-family:var(--font-mono);font-size:9.5px;font-weight:700;
  letter-spacing:0.04em;border-radius:4px;
}
.nb.p{
  background:var(--accent);border-color:var(--accent-lip);color:#FFFBF7;
  box-shadow:inset 0 1px 0 rgba(255,255,255,0.32),0 2px 0 var(--accent-lip);
}
.nb.p:hover{background:var(--accent-hi);}
.nb.p:active{box-shadow:0 0 0 var(--accent-lip);}
.nb.ok{background:var(--ok-bg);border-color:var(--led-g);color:var(--ok-txt);}
.nb.w{background:var(--warn-bg);border-color:var(--led-a);color:var(--warn-txt);}
.nb.d,.nb.bad{background:var(--bad-bg);border-color:var(--led-r);color:var(--bad-txt);}
.nb.act{background:var(--accent-soft);border-color:var(--accent);color:var(--accent);}

.nin,.ninp,.nsel{
  background:var(--well);border:1px solid var(--border-hi);
  color:var(--ink);padding:4px 6px;border-radius:4px;
  font-family:var(--font-mono);font-size:10.5px;
  box-shadow:var(--well-inset);
}
.nin{width:72px;}
.nin-w{width:112px;}
.nstat{font-family:var(--font-mono);font-size:9.5px;color:var(--ink2);line-height:1.45;font-variant-numeric:tabular-nums;}
.tog{
  display:inline-flex;align-items:center;gap:4px;
  font-family:var(--font-mono);font-size:9px;font-weight:700;
  letter-spacing:0.05em;color:var(--ink);
  background:var(--well);border:1px solid var(--border);
  padding:4px 7px;border-radius:4px;cursor:pointer;
}
.tog input{accent-color:var(--accent);}
.wp-list{display:flex;flex-direction:column;gap:4px;max-height:185px;overflow-y:auto;padding-right:2px;}
.wp-row{
  display:flex;align-items:center;justify-content:space-between;gap:4px;
  background:var(--well);border:1px solid var(--border);
  border-radius:4px;padding:4px 6px;
  font-family:var(--font-mono);font-size:9.5px;font-variant-numeric:tabular-nums;
}
.wp-row.sel{border-color:var(--accent);background:var(--accent-soft);}
.wp-tag{background:var(--accent);color:#FFFBF7;font-weight:700;padding:1px 5px;border-radius:3px;font-size:8.5px;}
.fs-meter{height:6px;background:var(--well);border:1px solid var(--border);border-radius:3px;overflow:hidden;box-shadow:var(--well-inset);}
.fs-fill{height:100%;background:var(--led-g);width:100%;transition:width 0.35s linear;}
.fs-fill.warn{background:var(--led-a);}
.fs-fill.bad{background:var(--led-r);}

/* ── Mixing-Console Fader Slider ─────────────────────────────────── */
input[type=range]{
  -webkit-appearance:none;appearance:none;background:transparent;height:20px;cursor:pointer;
}
input[type=range]::-webkit-slider-runnable-track{
  height:6px;border-radius:3px;background:var(--well);
  border:1px solid var(--border-hi);box-shadow:var(--well-inset);
}
input[type=range]::-moz-range-track{
  height:6px;border-radius:3px;background:var(--well);
  border:1px solid var(--border-hi);box-shadow:var(--well-inset);
}
input[type=range]::-webkit-slider-thumb{
  -webkit-appearance:none;appearance:none;
  width:14px;height:18px;margin-top:-7px;border-radius:2px;
  background:linear-gradient(90deg,var(--accent-dn) 0%,var(--accent-dn) 44%,#FFFBF7 44%,#FFFBF7 56%,var(--accent-dn) 56%,var(--accent-dn) 100%);
  border:1px solid var(--accent-lip);
  box-shadow:0 2px 0 var(--accent-lip),0 2px 5px rgba(0,0,0,0.28);
}
input[type=range]::-moz-range-thumb{
  width:14px;height:18px;border-radius:2px;
  background:linear-gradient(90deg,var(--accent-dn) 0%,var(--accent-dn) 44%,#FFFBF7 44%,#FFFBF7 56%,var(--accent-dn) 56%,var(--accent-dn) 100%);
  border:1px solid var(--accent-lip);
  box-shadow:0 2px 0 var(--accent-lip);
}

/* ── Reduced Motion Support ──────────────────────────────────────── */
@media(prefers-reduced-motion:reduce){
  .sw-ind,.sub-ind,.sig-meter i,.pill.pulse,.mbar-f,.fs-fill{animation:none!important;transition:none!important;}
}

/* ── Responsive Orientation Layouts ──────────────────────────────── */
@media(orientation:landscape){
  header{height:44px;}
  .gs-body{display:grid;grid-template-columns:188px 1fr 182px;grid-template-rows:100%;padding:6px;gap:6px;}
  .panel-card,.vp-panel{height:100%;}
}
@media(orientation:portrait){
  header{flex-wrap:wrap;padding:5px 7px;gap:5px;}
  .sw-grp{order:3;flex:1 1 100%;}
  .pills{order:2;margin-left:auto;}
  .gs-body{display:grid;grid-template-columns:1fr 152px;grid-template-rows:minmax(230px,1fr) auto;padding:5px;gap:5px;overflow-y:auto;}
  .vp-panel{grid-column:1 / -1;grid-row:1;}
  .panel-drive{grid-column:1;grid-row:2;}
  .panel-actions{grid-column:2;grid-row:2;}
  .joy-base{width:116px;height:116px;}
  .joy-knob{width:42px;height:42px;}
  .btn-dp{width:42px;height:36px;}
}
</style>
</head>
<body>
<header>
  <div class="brand">
    <svg class="logo-mark" viewBox="0 0 28 28" aria-hidden="true">
      <rect x="2" y="2" width="24" height="24" rx="5" fill="none" stroke="currentColor" stroke-width="2"/>
      <circle cx="9.5" cy="9.5" r="2.2" fill="#F2541B"/>
      <path d="M8 18.5 C10.5 14.5, 13.5 14.5, 15.5 18.5 C17 21.5, 19.5 17, 21 12" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"/>
    </svg>
    <div class="brand-txt">
      <span class="brand-name">SWAMN</span>
      <span class="brand-unit">UNIT: AL-01</span>
    </div>
    <span class="badge" id="link-badge" title="Tap to switch LoRa / ESP-NOW" onclick="setView('nav')">ESP-NOW</span>
    <button id="btn-theme" class="btn-xs btn-theme" title="Toggle Cream / Charcoal Theme" onclick="toggleTheme()">&#9680;</button>
    <button id="btn-fs" class="btn-xs" onclick="toggleFs()">FULL</button>
  </div>
  <div class="sw-grp" role="tablist">
    <div class="sw-ind" id="sw-ind"></div>
    <button id="sw-map" class="sw active" onclick="setView('map')">MAP</button>
    <button id="sw-mis" class="sw" onclick="setView('mission')">MISSION <span id="mis-cnt">(0)</span></button>
    <button id="sw-nav" class="sw" onclick="setView('nav')">NAV &amp; FS</button>
  </div>
  <div class="pills">
    <button id="ind-idle" class="pill info" style="cursor:pointer;" title="Tap to Reset Idle Timer" onclick="pingIdle()">IDLE --:--</button>
    <div id="ind-link" class="pill">LINK</div>
    <div id="ind-gps" class="pill">GPS</div>
    <div id="ind-mag" class="pill">MAG</div>
    <div id="ind-bat" class="pill">--V</div>
  </div>
</header>

<div class="gs-body">
  <!-- LEFT: 01 / DRIVE -->
  <div class="panel-drive panel-card">
    <div class="mod-hd"><span><span class="num">01</span> / DRIVE</span><span>CH.01</span></div>
    <div class="sub-sw">
      <div class="sub-ind" id="sub-ind"></div>
      <button id="sub-joy" class="sub-b active" onclick="setInput('joy')">JOYSTICK</button>
      <button id="sub-dpad" class="sub-b" onclick="setInput('dpad')">D-PAD</button>
    </div>
    <div id="joy-wrap" class="joy-wrap">
      <div id="joy-base" class="joy-base"><div id="joy-knob" class="joy-knob"></div></div>
    </div>
    <div id="dpad-wrap" class="dpad-wrap">
      <div class="dpad-row"><button class="btn-dp" id="b-fwd">&#9650;<span>FWD</span></button></div>
      <div class="dpad-row">
        <button class="btn-dp" id="b-left">&#9664;<span>L</span></button>
        <button class="btn-dp stop" id="b-stop">&#9632;</button>
        <button class="btn-dp" id="b-right">&#9654;<span>R</span></button>
      </div>
      <div class="dpad-row"><button class="btn-dp" id="b-rev">&#9660;<span>REV</span></button></div>
    </div>
    <div class="lcd-strip">
      <div class="meters">
        <div class="mbox">
          <div class="mbox-top"><span>THR.L</span><span id="d-left" class="mval">0%</span></div>
          <div class="mbar"><div id="bar-left" class="mbar-f"></div></div>
        </div>
        <div class="mbox">
          <div class="mbox-top"><span>THR.R</span><span id="d-right" class="mval">0%</span></div>
          <div class="mbar"><div id="bar-right" class="mbar-f"></div></div>
        </div>
      </div>
    </div>
    <div class="grille" aria-hidden="true"></div>
  </div>

  <!-- CENTER: 02 / WORK BAY -->
  <div class="vp-panel">
    <div class="mod-hd vp-hd">
      <span><span class="num">02</span> / WORK BAY · <span id="vp-sub-lbl">RADAR</span></span>
      <span>SPEC_PANEL</span>
    </div>
    <div id="fs-banner" class="fs-banner">
      <span id="fs-b-txt">FAILSAFE ACTIVE</span>
      <button class="btn-xs" style="background:var(--lcd);border-color:var(--sage);color:var(--sage);box-shadow:none;" onclick="resumeManual()">MANUAL</button>
    </div>
    <div class="vp-stage">
      <span class="ctick tl" aria-hidden="true"></span>
      <span class="ctick tr" aria-hidden="true"></span>
      <span class="ctick bl" aria-hidden="true"></span>
      <span class="ctick br" aria-hidden="true"></span>

      <div id="map-viewport" class="vp-box">
        <canvas id="radar-canvas"></canvas>
        <div id="leaflet-map"></div>
        <div class="hud-ov">
          <div class="htag"><span class="hlbl">GPS</span><span id="hud-fix" class="hval" style="color:#E6493C;">SRCH</span></div>
          <div class="htag"><span class="hlbl">HDG</span><span id="hud-hdg" class="hval">--&deg;</span></div>
          <div class="htag"><span class="hlbl">SPD</span><span id="hud-spd" class="hval">0.0</span></div>
          <div class="htag"><span class="hlbl">HOME</span><span id="hud-home" class="hval">--</span></div>
          <div class="htag"><span class="hlbl">TRAIL</span><span id="hud-dist" class="hval">0m</span></div>
          <div class="htag"><span class="hlbl">MODE</span><span id="hud-mode" class="hval">MANUAL</span></div>
          <div class="sig-meter" aria-hidden="true"><i></i><i></i><i></i><i></i></div>
        </div>
        <div class="fabs">
          <button class="fab" title="Center Boat" onclick="centerBoat()">&#8982;</button>
          <button class="fab" id="fab-wp" title="Tap Map/Radar to Add Waypoint" onclick="toggleWpTap()">&#9673;</button>
          <button class="fab" title="Zoom In" onclick="zoomMap(1.4)">+</button>
          <button class="fab" title="Zoom Out" onclick="zoomMap(0.7)">&minus;</button>
          <button class="fab" id="fab-layer" title="Map / Offline Radar" onclick="toggleLayer()">R</button>
        </div>
        <div id="wp-inspect" class="wp-inspect">
          <div class="nrow" style="justify-content:space-between;">
            <b id="wi-title" class="mono" style="font-size:10px;color:var(--accent);">W1</b>
            <button class="btn-xs" onclick="closeWpInspect()">&#10005;</button>
          </div>
          <div id="wi-info" class="nstat">--</div>
          <div class="nrow">
            <button class="nb" onclick="moveWp(inspIdx,-1)">&#9650;</button>
            <button class="nb" onclick="moveWp(inspIdx,1)">&#9660;</button>
            <button class="nb ok" onclick="orbitInspWp()">Orbit</button>
            <button class="nb d" onclick="delWp(inspIdx)">Del</button>
          </div>
        </div>
        <div id="wp-quick" class="wp-quick">
          <span id="wq-stat" class="nstat" style="color:var(--ink);">TAP MAP/RADAR TO ADD WP</span>
          <div class="nrow">
            <button class="nb" onclick="addBoatWp()">+Boat</button>
            <button class="nb" onclick="undoWp()">Undo</button>
            <button class="nb" onclick="setView('mission')">Edit</button>
            <button class="nb p" onclick="sendMission()">Launch</button>
          </div>
        </div>
      </div>

      <!-- ON-PHONE MISSION DRAWER / EDITOR -->
      <div id="mission-viewport" class="vp-box">
        <div class="nav-grid">
          <div class="ncard">
            <h4><span><span class="mnum">01</span> / Waypoint Builder</span><span id="wp-route-stat" style="color:var(--ink2);font-family:var(--font-mono);">0/32 | 0m</span></h4>
            <div class="nrow">
              <button class="nb p" onclick="startTapBuild()">+ Tap Map/Radar</button>
              <button class="nb ok" onclick="addBoatWp()">+ Boat Pos</button>
              <button class="nb" onclick="addPhoneGpsWp()">+ Phone GPS</button>
            </div>
            <div class="nrow">
              <input id="wp-in-lat" class="nin nin-w" type="number" step="any" placeholder="Lat e.g. 25.297">
              <input id="wp-in-lon" class="nin nin-w" type="number" step="any" placeholder="Lon e.g. 83.106">
              <button class="nb" onclick="addManualWp()">+ Add</button>
            </div>
            <div class="nrow">
              <label class="tog"><input type="checkbox" id="chk-mis-rth" checked onchange="syncMissionFlags()"> RTH on Complete</label>
              <label class="tog"><input type="checkbox" id="chk-mis-loop" onchange="syncMissionFlags()"> Loop Patrol</label>
            </div>
            <div class="nrow">
              <button class="nb p" onclick="sendMission()">Send &amp; Start Mission</button>
              <button class="nb" onclick="undoWp()">Undo</button>
              <button class="nb d" onclick="clearAllWps()">Clear WPs</button>
              <button class="nb w" onclick="resumeManual()">Stop</button>
            </div>
            <div id="wp-list" class="wp-list">
              <div class="nstat">No waypoints yet. Tap Map/Radar pin or generate a pattern.</div>
            </div>
          </div>

          <div class="ncard">
            <h4><span><span class="mnum">02</span> / Pattern Generator</span></h4>
            <div class="nrow">
              <select id="pat-type" class="nsel">
                <option value="line">Out &amp; Back Line</option>
                <option value="box">Survey Box / Grid</option>
                <option value="circle">Circle / Orbit Ring</option>
              </select>
              <select id="pat-ref" class="nsel">
                <option value="boat">Around Boat</option>
                <option value="home">Around Home</option>
                <option value="center">Map/Radar Ref</option>
              </select>
            </div>
            <div class="nrow">
              <span class="nstat">Span/R(m):</span><input id="pat-len" class="nin" type="number" value="30" min="5" max="400">
              <span class="nstat">Width(m):</span><input id="pat-wid" class="nin" type="number" value="20" min="5" max="400">
            </div>
            <div class="nrow">
              <span class="nstat">Brg(&deg;):</span><input id="pat-brg" class="nin" type="number" value="0" min="0" max="359">
              <button class="nb" onclick="useBoatHdgPat()">Boat Hdg</button>
              <span class="nstat">Pts:</span><input id="pat-cnt" class="nin" style="width:50px;" type="number" value="6" min="2" max="16">
            </div>
            <div class="nrow">
              <button class="nb p" onclick="genPattern(true)">Generate (Replace)</button>
              <button class="nb ok" onclick="genPattern(false)">Append Pattern</button>
            </div>

            <h4 style="margin-top:4px;"><span><span class="mnum">03</span> / Saved Presets</span><span>OFFLINE</span></h4>
            <div class="nrow">
              <input id="pre-name" class="nin nin-w" type="text" placeholder="Preset name">
              <button class="nb ok" onclick="savePreset()">Save</button>
            </div>
            <div class="nrow">
              <select id="pre-sel" class="nsel" style="flex:1;min-width:110px;"></select>
              <button class="nb p" onclick="loadPreset()">Load</button>
              <button class="nb d" onclick="delPreset()">Del</button>
            </div>
          </div>
        </div>
      </div>

      <!-- NAV / FAILSAFE / HELM ASSIST / COMPASS CAL -->
      <div id="nav-viewport" class="vp-box">
        <div class="nav-grid">
          <div class="ncard">
            <h4><span><span class="mnum">01</span> / Failsafe Shield</span><span id="fs-reason-lbl" style="color:var(--accent);">NONE</span></h4>
            <div class="nrow" style="justify-content:space-between;">
              <span class="nstat">Idle RTH: <b id="fs-idle-txt" style="color:var(--accent);">05:00</b></span>
              <span class="nstat">Link RTH: <b id="fs-link-txt" style="color:var(--ink);">--</b></span>
              <button class="nb ok" onclick="pingIdle()">I'm Here</button>
            </div>
            <div class="fs-meter"><div id="fs-idle-bar" class="fs-fill"></div></div>
            <div class="nrow">
              <span class="nstat">Auto-RTH:</span>
              <button class="nb fs-id" data-s="60" onclick="setIdlePreset(60)">1m</button>
              <button class="nb fs-id" data-s="180" onclick="setIdlePreset(180)">3m</button>
              <button class="nb fs-id act" data-s="300" onclick="setIdlePreset(300)">5m</button>
              <button class="nb fs-id" data-s="600" onclick="setIdlePreset(600)">10m</button>
              <button class="nb fs-id" data-s="0" onclick="setIdlePreset(0)">OFF</button>
            </div>
            <div class="nrow">
              <span class="nstat">Link(s):</span><input id="in-link-s" class="nin" style="width:52px;" type="number" value="60" min="0" max="600">
              <span class="nstat">Bat(V):</span><input id="in-vbat-v" class="nin" style="width:52px;" type="number" value="0" min="0" max="25" step="0.1" title="0=OFF, e.g. 10.8V">
              <button class="nb" onclick="setVbatPreset(0)">OFF</button>
              <button class="nb" onclick="setVbatPreset(10.8)">10.8V</button>
              <button class="nb" onclick="setVbatPreset(11.1)">11.1V</button>
            </div>
            <div class="nrow">
              <label class="tog"><input type="checkbox" id="chk-auto-home" checked onchange="sendFsFlag('auto_home',this.checked)"> Auto-Home</label>
              <label class="tog"><input type="checkbox" id="chk-fs-mrth" checked onchange="sendFsFlag('mission_rth',this.checked)"> Mission RTH</label>
              <label class="tog"><input type="checkbox" id="chk-fs-loop" onchange="sendFsFlag('mission_loop',this.checked)"> Loop</label>
              <label class="tog"><input type="checkbox" id="chk-gps-hold" checked onchange="sendFsFlag('gps_loss_hold',this.checked)"> GPS Hold</label>
            </div>
            <div class="nrow">
              <button class="nb p" onclick="sendFailsafe()">Apply Failsafe Config</button>
            </div>
          </div>

          <div class="ncard">
            <h4><span><span class="mnum">02</span> / Helm Assist</span><span>FADER</span></h4>
            <div class="nrow">
              <button class="nb p" onclick="sendMode('rth')">Come Home Now (RTH)</button>
              <button class="nb" onclick="resumeManual()">Resume Manual</button>
            </div>
            <div class="nrow">
              <span class="nstat">Trim: <b id="trim-val" style="color:var(--accent);">0</b></span>
              <input id="in-trim" type="range" min="-20" max="20" value="0" style="flex:1;" oninput="previewTrim(this.value)" onchange="applyTrim(this.value)">
              <button class="nb" onclick="applyTrim(0)">0</button>
            </div>
            <div class="nrow">
              <span class="nstat">Hdg Hold:</span>
              <input id="in-hdg" class="nin" style="width:58px;" type="number" value="-1" min="-1" max="359" title="-1 = Current Hdg">
              <button class="nb" onclick="setCurHdgInput()">Cur</button>
              <button class="nb ok" onclick="cmdHdgHold()">Hold Hdg</button>
              <button class="nb p" onclick="cmdCruise()">Cruise</button>
            </div>
            <div class="nrow">
              <span class="nstat">Orbit R(m):</span>
              <input id="in-orbit-r" class="nin" style="width:52px;" type="number" value="8" min="2" max="100">
              <button class="nb ok" onclick="cmdOrbit('boat')">Orbit Boat</button>
              <button class="nb" onclick="cmdOrbit('home')">Orbit Home</button>
            </div>
            <div class="nrow">
              <span class="nstat">Anchor(m):</span>
              <input id="in-loiter-r" class="nin" style="width:52px;" type="number" value="2" min="1" max="30">
              <button class="nb ok" onclick="sendMode('loiter')">Drop Anchor</button>
            </div>
            <div class="nrow">
              <span class="nstat">Fence(m):</span>
              <input id="in-fence-r" class="nin" style="width:56px;" type="number" value="60" min="10" max="500">
              <button class="nb w" onclick="sendMode('fence_on')">Arm Fence</button>
              <button class="nb" onclick="sendMode('fence_off')">Fence Off</button>
            </div>
          </div>

          <div class="ncard">
            <h4><span><span class="mnum">03</span> / Compass Cal</span><span>ALIGN</span></h4>
            <div class="nstat" id="cal-stat">Waiting for boat compass...</div>
            <div class="nrow">
              <button class="nb p" id="b-spin" onclick="toggleSpinCal()">1. Start 360 Spin</button>
              <button class="nb" onclick="calCmd('invert',-1)">2. Flip CW/CCW</button>
            </div>
            <div class="nrow">
              <span class="nstat">Front(&deg;):</span>
              <input id="in-bow" class="nin" type="number" value="0" min="0" max="359.9" step="0.5">
              <button class="nb ok" onclick="alignBow()">3. Set Boat Front</button>
            </div>
            <div class="nrow">
              <button class="nb w" onclick="calCmd('reset',0)">Reset Cal</button>
              <button class="nb" onclick="calCmd('status',0)">Refresh</button>
            </div>
            <div class="nstat">Point nose North (0&deg;) or enter bearing above, then tap Set Boat Front.</div>
          </div>

          <div class="ncard">
            <h4><span><span class="mnum">04</span> / Radio Link</span><span>RF</span></h4>
            <div class="nstat">Active Link: <b id="link-cur-lbl" style="color:var(--accent);">ESP-NOW</b></div>
            <div class="nrow">
              <button class="nb p" id="b-lnk-lora" onclick="switchRadioLink('lora', false)">Both &rarr; LoRa</button>
              <button class="nb ok" id="b-lnk-esp" onclick="switchRadioLink('espnow', false)">Both &rarr; ESP-NOW</button>
            </div>
            <div class="nrow">
              <button class="nb" onclick="switchRadioLink('lora', true)">Remote &rarr; LoRa</button>
              <button class="nb" onclick="switchRadioLink('espnow', true)">Remote &rarr; ESP-NOW</button>
            </div>
            <div class="nstat">Switch Both commands Boat first, then Remote. Use Remote Only if out of sync.</div>
          </div>

          <div class="ncard">
            <h4><span><span class="mnum">05</span> / Wi-Fi STA</span><span>MAPS</span></h4>
            <div class="nstat">Status: <b id="sta-stat" style="color:var(--ink3);">Disconnected</b></div>
            <div class="nstat" id="sta-link-row" style="display:none;">Open: <a id="sta-ip-lnk" href="#" style="color:var(--accent);font-weight:700;">--</a> &bull; <a href="http://swamn.local" style="color:var(--accent);font-weight:700;">swamn.local</a></div>
            <div class="nrow">
              <input class="ninp" id="in-sta-ssid" type="text" placeholder="Wi-Fi SSID" style="flex:1;min-width:90px;">
              <input class="ninp" id="in-sta-pass" type="password" placeholder="Password" style="flex:1;min-width:90px;">
            </div>
            <div class="nrow">
              <button class="nb p" onclick="wifiConnect()">Connect &amp; Save</button>
              <button class="nb bad" onclick="wifiDisconnect()">Disconnect</button>
            </div>
            <div class="nstat">Connects ESP32 to your router/hotspot for internet &amp; Google Maps.</div>
          </div>
        </div>
      </div>
      <div id="toast" class="toast"></div>
    </div>
  </div>

  <!-- RIGHT: 03 / ACTIONS -->
  <div class="panel-actions panel-card">
    <div class="mod-hd"><span><span class="num">03</span> / ACTIONS</span><span>TX-01</span></div>
    <div class="matrix-wrap" onclick="cycleMatrixMode()" title="Tap to cycle LED matrix mode">
      <canvas id="led-matrix" width="155" height="35"></canvas>
      <div class="matrix-meta"><span>DOT 31&times;7</span><b id="mtx-mode">TEXT</b></div>
    </div>
    <button class="btn-em" onclick="emergencyStop()">ALL-STOP</button>
    <div class="sbar">
      <div class="stitle"><span>SPEED LIMIT</span><b id="spd-lbl">40%</b></div>
      <div class="sbtns">
        <button class="spdb" id="sp-25" onclick="setSpeed(25)">25%</button>
        <button class="spdb active" id="sp-40" onclick="setSpeed(40)">40%</button>
        <button class="spdb" id="sp-65" onclick="setSpeed(65)">65%</button>
        <button class="spdb" id="sp-100" onclick="setSpeed(100)">MAX</button>
      </div>
    </div>
    <div class="qgrid">
      <button class="qb" onclick="sendMode('sethome')">SET HOME</button>
      <button class="qb rth" id="b-rth" onclick="sendMode('rth')">COME HOME</button>
      <button class="qb" id="b-anc" onclick="sendMode('loiter')">ANCHOR</button>
      <button class="qb" id="b-ping" onclick="pingIdle()">I'M HERE</button>
      <button class="qb" id="b-hh" onclick="quickHdgHold()">HDG HOLD</button>
      <button class="qb" id="b-clr" onclick="clearTrail()">CLR TRAIL</button>
    </div>
    <div class="grille" aria-hidden="true"></div>
  </div>
</div>

<script>
// ── Theme Persistence (Matte Cream / TX-6 Charcoal) ──────────────────
function applyTheme(t){
  const theme = (t === 'dark') ? 'dark' : 'light';
  document.documentElement.setAttribute('data-theme', theme);
  const meta = document.getElementById('meta-theme');
  if(meta) meta.content = theme === 'dark' ? '#1C1C1A' : '#ECEAE4';
  const btn = document.getElementById('btn-theme');
  if(btn) btn.innerText = theme === 'dark' ? '\u2600' : '\u25D0';
  try{ localStorage.setItem('swamn_theme', theme); }catch(_){}
  if(typeof renderRadar === 'function') renderRadar();
}
function toggleTheme(){
  vib(12);
  applyTheme(document.documentElement.getAttribute('data-theme') === 'dark' ? 'light' : 'dark');
}
try{
  const savedTheme = localStorage.getItem('swamn_theme');
  if(savedTheme === 'dark' || savedTheme === 'light') applyTheme(savedTheme);
}catch(_){}

// ── State ────────────────────────────────────────────────────────────
let maxSpeed = 40, driveInt = null, curL = 0, curR = 0, activeDir = null;
let curView = 'map', curLayer = 'radar', wpTapMode = false, calSpinning = false;
let trail = [], totalDistM = 0, startPt = null, homePt = null, vessel = null, phonePt = null;
let missionWps = [], inspIdx = -1, missionRth = true, missionLoop = false;
let ws = null, wsOk = false, lastTxMs = 0, lastSentL = null, lastSentR = null;
let lastTlm = {}, prevFs = {}, idleRthS = 300, idleRemS = 300, lastIdleSyncMs = 0, clearArmMs = 0;
let curTrim = 0, fsBannerAckReason = '', orbitPt = null, orbitRadM = 8, userChoseRadar = false;

const MAX_WPS = 32, PRESET_KEY = 'swamn_esp_presets_v1';
const canvas = document.getElementById('radar-canvas'), ctx = canvas.getContext('2d');
let rZoom = 2.5, panX = 0, panY = 0;
let lMap = null, lLine = null, lRoute = null, lRetLine = null, lHdgRay = null, lBoat = null, lHome = null, lWps = null, lFence = null, lOrbit = null;
let gHyb = null, gSat = null, gMap = null, osmLyr = null, tileLoadedOk = false, tileErrCount = 0, userManuallyChoseMap = false, leafletLoading = false;

function vib(ms=20){ if(navigator.vibrate) navigator.vibrate(ms); }
let toastTmr = null;
function toast(msg, ms=2400){
  const el = document.getElementById('toast');
  el.innerText = msg; el.style.display = 'block';
  clearTimeout(toastTmr);
  toastTmr = setTimeout(()=>{ el.style.display = 'none'; }, ms);
}

function updateThrusterBars(l, r){
  const dl = document.getElementById('d-left');
  const dr = document.getElementById('d-right');
  const bl = document.getElementById('bar-left');
  const br = document.getElementById('bar-right');
  if(dl) dl.innerText = l + '%';
  if(dr) dr.innerText = r + '%';
  if(bl){ bl.style.width = Math.min(100, Math.abs(l)) + '%'; bl.style.background = l < 0 ? '#F2541B' : 'var(--sage)'; }
  if(br){ br.style.width = Math.min(100, Math.abs(r)) + '%'; br.style.background = r < 0 ? '#F2541B' : 'var(--sage)'; }
}

// ── Interactive 31x7 LED Dot-Matrix Display (~12fps, Low-Power) ──────
const mtxCv = document.getElementById('led-matrix');
const mtxCtx = mtxCv ? mtxCv.getContext('2d') : null;
const MTX_W = 31, MTX_H = 7;
const MTX_MODES = ['TEXT', 'WAVE', 'CLOCK', 'SCAN'];
let mtxModeIdx = 0, mtxFrame = 0, mtxLastMs = 0, mtxRaf = null;
const prefersReducedMotion = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;

const FONT3 = {
  '0':[7,5,5,5,7],'1':[2,6,2,2,7],'2':[7,1,7,4,7],'3':[7,1,7,1,7],'4':[5,5,7,1,1],
  '5':[7,4,7,1,7],'6':[7,4,7,5,7],'7':[7,1,1,1,1],'8':[7,5,7,5,7],'9':[7,5,7,1,7],
  'A':[2,5,7,5,5],'B':[6,5,6,5,6],'C':[7,4,4,4,7],'D':[6,5,5,5,6],'E':[7,4,6,4,7],
  'F':[7,4,6,4,4],'G':[7,4,5,5,7],'H':[5,5,7,5,5],'I':[7,2,2,2,7],'J':[1,1,1,5,7],
  'K':[5,5,6,5,5],'L':[4,4,4,4,7],'M':[5,7,7,5,5],'N':[5,7,7,7,5],'O':[7,5,5,5,7],
  'P':[7,5,7,4,4],'Q':[7,5,5,7,1],'R':[7,5,6,5,5],'S':[7,4,7,1,7],'T':[7,2,2,2,2],
  'U':[5,5,5,5,7],'V':[5,5,5,5,2],'W':[5,5,7,7,5],'X':[5,5,2,5,5],'Y':[5,5,2,2,2],
  'Z':[7,1,2,4,7],'-':[0,0,7,0,0],':':[0,2,0,2,0],'.':[0,0,0,0,2],'/':[1,1,2,4,4],
  ' ':[0,0,0,0,0]
};
function cycleMatrixMode(){
  vib(12);
  mtxModeIdx = (mtxModeIdx + 1) % MTX_MODES.length;
  const lbl = document.getElementById('mtx-mode');
  if(lbl) lbl.innerText = MTX_MODES[mtxModeIdx];
  drawMatrix();
}
function drawMatrix(){
  if(!mtxCtx) return;
  const cw = mtxCv.width, ch = mtxCv.height;
  mtxCtx.clearRect(0, 0, cw, ch);
  const stepX = cw / MTX_W, stepY = ch / MTX_H;
  const rad = Math.min(stepX, stepY) * 0.36;
  const grid = Array.from({length:MTX_H}, ()=>Array(MTX_W).fill(0)); // 0=off, 1=sage, 2=orange
  const mode = MTX_MODES[mtxModeIdx];

  if(mode === 'TEXT'){
    const hdg = lastTlm.fused_heading_deg !== undefined ? Math.round(lastTlm.fused_heading_deg) : (lastTlm.heading_deg !== undefined ? Math.round(lastTlm.heading_deg) : '--');
    const txt = `SWAMN AL-01  ${(lastTlm.link||'ESP').toUpperCase()}  HDG:${hdg}  `;
    const cols = [];
    for(let i=0;i<txt.length;i++){
      const g = FONT3[txt[i].toUpperCase()] || FONT3[' '];
      for(let x=0;x<3;x++){
        let col = 0;
        for(let y=0;y<5;y++){ if((g[y]>>(2-x))&1) col |= (1<<y); }
        cols.push(col);
      }
      cols.push(0);
    }
    const off = prefersReducedMotion ? 0 : (mtxFrame % cols.length);
    for(let x=0;x<MTX_W;x++){
      const col = cols[(x + off) % cols.length];
      for(let y=0;y<5;y++){
        if((col>>y)&1) grid[y+1][x] = (txt[Math.floor(((x+off)%cols.length)/4)]==='-' || (lastTlm.rth_active && x%4===0)) ? 2 : 1;
      }
    }
  } else if(mode === 'WAVE'){
    const amp = Math.max(0.45, Math.min(1, (Math.abs(curL)+Math.abs(curR))/160 + 0.35));
    for(let x=0;x<MTX_W;x++){
      const v = Math.sin(x * 0.45 + mtxFrame * 0.42) * Math.cos(x * 0.12 - mtxFrame * 0.15) * amp;
      const y = Math.round(3 + v * 2.8);
      if(y>=0 && y<MTX_H){
        grid[y][x] = (y === 0 || y === 6) ? 2 : 1;
        if(y > 3 && y-1>=0) grid[y-1][x] = 1;
        if(y < 3 && y+1<MTX_H) grid[y+1][x] = 1;
      }
    }
  } else if(mode === 'CLOCK'){
    const now = new Date();
    const hh = String(now.getHours()).padStart(2,'0');
    const mm = String(now.getMinutes()).padStart(2,'0');
    const sep = (Math.floor(mtxFrame/6)%2===0) ? ':' : ' ';
    const str = hh + sep + mm;
    let cx = 6;
    for(let i=0;i<str.length;i++){
      const g = FONT3[str[i]] || FONT3[' '];
      const w = (str[i]===':' || str[i]===' ') ? 1 : 3;
      for(let x=0;x<w;x++){
        for(let y=0;y<5;y++){
          const bit = (w===1) ? ((g[y]>>1)&1) : ((g[y]>>(2-x))&1);
          if(bit && cx+x<MTX_W) grid[y+1][cx+x] = (str[i]===':') ? 2 : 1;
        }
      }
      cx += w + 1;
    }
  } else {
    const pos = Math.round((Math.sin(mtxFrame * 0.24) * 0.5 + 0.5) * (MTX_W - 1));
    for(let x=0;x<MTX_W;x++){
      const d = Math.abs(x - pos);
      if(d === 0){ for(let y=0;y<MTX_H;y++) grid[y][x] = 2; }
      else if(d <= 2){ for(let y=1;y<MTX_H-1;y++) grid[y][x] = 1; }
      else if(d === 3){ grid[3][x] = 1; }
    }
  }

  for(let y=0;y<MTX_H;y++){
    for(let x=0;x<MTX_W;x++){
      const s = grid[y][x];
      const px = x * stepX + stepX * 0.5;
      const py = y * stepY + stepY * 0.5;
      mtxCtx.beginPath();
      mtxCtx.arc(px, py, rad, 0, Math.PI * 2);
      if(s === 2){
        mtxCtx.fillStyle = '#F2541B';
        mtxCtx.shadowColor = '#F2541B';
        mtxCtx.shadowBlur = 4;
      } else if(s === 1){
        mtxCtx.fillStyle = '#B7D3A8';
        mtxCtx.shadowColor = 'rgba(183,211,168,0.6)';
        mtxCtx.shadowBlur = 3;
      } else {
        mtxCtx.fillStyle = 'rgba(183,211,168,0.11)';
        mtxCtx.shadowBlur = 0;
      }
      mtxCtx.fill();
    }
  }
  mtxCtx.shadowBlur = 0;
}
function tickMatrix(ts){
  if(document.hidden || prefersReducedMotion){ mtxRaf = null; return; }
  if(ts - mtxLastMs >= 83){ // ~12 fps cap
    mtxLastMs = ts;
    mtxFrame++;
    drawMatrix();
  }
  mtxRaf = requestAnimationFrame(tickMatrix);
}
function startMatrixLoop(){
  drawMatrix();
  if(!prefersReducedMotion && !document.hidden && !mtxRaf){
    mtxLastMs = 0;
    mtxRaf = requestAnimationFrame(tickMatrix);
  }
}

// ── WebSocket + HTTP Bridge ──────────────────────────────────────────
function connectWs(){
  try{
    ws = new WebSocket(`ws://${location.hostname || '192.168.4.1'}:81`);
    ws.onopen  = () => { wsOk = true; };
    ws.onclose = () => { wsOk = false; setTimeout(connectWs, 1500); };
    ws.onerror = () => { wsOk = false; };
    ws.onmessage = (ev) => {
      try {
        const d = JSON.parse(ev.data);
        if(d && d.event === 'cmd_rejected'){
          if(d.cmd === 'rth' && !d.home_set){
            toast('RTH rejected — Home not set! Tap SET HOME first');
          } else if(d.cmd === 'mission'){
            toast('Mission rejected — incomplete or invalid waypoints');
          } else if(d.cmd === 'waypoint'){
            toast(`Waypoint #${(d.idx ?? 0) + 1} rejected by boat — upload aborted`);
          } else if(d.cmd === 'sethome' && !d.fix){
            toast('Set Home rejected — waiting for GPS fix');
          } else if((d.cmd === 'hdg_hold' || d.cmd === 'cruise') && !d.compass_ok){
            toast('Heading mode rejected — compass/heading not ready');
          } else if((d.cmd === 'loiter' || d.cmd === 'orbit' || d.cmd === 'fence_on') && !d.fix){
            toast(`${d.cmd.toUpperCase()} rejected — waiting for GPS fix`);
          } else if(!d.fix){
            toast('Command rejected — waiting for GPS fix');
          } else {
            toast(`Boat rejected ${d.cmd || 'mode'} command`);
          }
          return;
        }
        if(d && d.event === 'cmd_timeout'){
          if(d.cmd === 'waypoint'){
            toast(`Waypoint #${(d.idx ?? 0) + 1}/${d.total || '?'} timed out — retry Launch`);
          } else if(d.cmd === 'wp_clear'){
            toast('Waypoint clear timed out — check boat link');
          } else if(d.cmd === 'mission'){
            toast('Mission start timed out — check boat link & retry');
          } else {
            toast(`Command ${d.cmd || ''} timed out — no ACK from boat`);
          }
          return;
        }
        if(d && d.event === 'mission_started'){
          toast(`Mission started (${d.total || missionWps.length} WPs)`);
          return;
        }
        handleTelemetry(d);
      } catch(_){}
    };
  }catch(_){ wsOk = false; }
}
function sendJson(obj, httpFallbackUrl){
  if(ws && wsOk && ws.readyState === 1){
    ws.send(JSON.stringify(obj));
    return true;
  }
  if(httpFallbackUrl) fetch(httpFallbackUrl).catch(()=>{});
  return false;
}

// ── Fullscreen & View Switcher (with Sliding Indicator) ──────────────
function toggleFs(){
  vib();
  if(!document.fullscreenElement){
    document.documentElement.requestFullscreen?.().then(()=>{
      screen.orientation?.lock?.('landscape').catch(()=>{});
    }).catch(()=>{});
  } else document.exitFullscreen?.().catch(()=>{});
}
function setView(v){
  curView = v;
  const idx = v==='map' ? 0 : (v==='mission' ? 1 : 2);
  const ind = document.getElementById('sw-ind');
  if(ind) ind.style.transform = `translateX(${idx*100}%)`;
  document.getElementById('sw-map').classList.toggle('active', v==='map');
  document.getElementById('sw-mis').classList.toggle('active', v==='mission');
  document.getElementById('sw-nav').classList.toggle('active', v==='nav');
  document.getElementById('map-viewport').style.display = (v==='map') ? 'block' : 'none';
  document.getElementById('mission-viewport').style.display = (v==='mission') ? 'block' : 'none';
  document.getElementById('nav-viewport').style.display = (v==='nav') ? 'block' : 'none';
  const subLbl = document.getElementById('vp-sub-lbl');
  if(subLbl) subLbl.innerText = v==='map' ? (curLayer==='radar'?'RADAR':'MAP') : (v==='mission'?'MISSION':'NAV & FS');
  if(v==='map'){
    if(curLayer==='radar') resizeRadar();
    else if(lMap) setTimeout(()=>lMap.invalidateSize(),100);
  } else if(v==='mission'){
    renderWpList();
  } else {
    calCmd('status', 0);
  }
}

// ── Virtual Joystick & D-Pad (Mobile Multi-Guard Release Engine) ─────
const joyBase = document.getElementById('joy-base'), joyKnob = document.getElementById('joy-knob');
let jAct = false, activeJoyPtr = null, activeDpadPtr = null, jCX = 0, jCY = 0, keyDriving = false;
const jR = 44;
const driveSid = Math.floor(Math.random()*65000) + 1;
let driveSeq = 0, driveInFlight = false, pendingHttpDrive = null, driveAbort = null;

function resetJoyVisual(){
  jAct = false; activeJoyPtr = null;
  joyKnob.style.transform = 'translate(-50%,-50%)';
}
function forceReleaseControls(){
  const needStop = jAct || activeDir !== null || keyDriving || curL !== 0 || curR !== 0 || driveInt !== null || driveInFlight || pendingHttpDrive !== null;
  resetJoyVisual();
  activeDpadPtr = null; keyDriving = false;
  document.querySelectorAll('.btn-dp.pressed').forEach(b=>b.classList.remove('pressed'));
  if(needStop) stopMotorsOnly();
}

joyBase.addEventListener('pointerdown', (e)=>{
  e.preventDefault();
  if(jAct && activeJoyPtr !== null && e.pointerId !== activeJoyPtr) return;
  jAct = true; activeJoyPtr = e.pointerId;
  try{ joyBase.setPointerCapture(e.pointerId); }catch(_){}
  const r = joyBase.getBoundingClientRect(); jCX = r.left+r.width/2; jCY = r.top+r.height/2;
  vib(); moveJoy(e, true);
  clearInterval(driveInt);
  driveInt = setInterval(()=>{
    if(jAct) sendDrive(curL, curR, true);
    else clearInterval(driveInt);
  }, 150);
});
joyBase.addEventListener('pointermove', (e)=>{
  if(!jAct) return;
  if(activeJoyPtr !== null && e.pointerId !== activeJoyPtr) return;
  if(e.pointerType === 'mouse' && e.buttons === 0){ endJoy(e); return; }
  e.preventDefault(); moveJoy(e);
});
const endJoy = (e)=>{
  if(!jAct) return;
  if(activeJoyPtr !== null && e && e.pointerId !== undefined && e.pointerId !== activeJoyPtr) return;
  try{ if(e && e.pointerId !== undefined) joyBase.releasePointerCapture(e.pointerId); }catch(_){}
  resetJoyVisual();
  stopMotorsOnly();
};
joyBase.addEventListener('pointerup', endJoy);
joyBase.addEventListener('pointercancel', endJoy);
joyBase.addEventListener('lostpointercapture', ()=>{ if(jAct){ resetJoyVisual(); stopMotorsOnly(); } });
joyBase.addEventListener('contextmenu', (e)=>{ e.preventDefault(); });
joyBase.addEventListener('selectstart', (e)=>{ e.preventDefault(); });
joyBase.addEventListener('touchend', (e)=>{ if(jAct && (!e.touches || e.touches.length===0)){ resetJoyVisual(); stopMotorsOnly(); } }, {passive:true});
joyBase.addEventListener('touchcancel', ()=>{ if(jAct){ resetJoyVisual(); stopMotorsOnly(); } }, {passive:true});

window.addEventListener('pointerup', (e)=>{
  if(jAct && (activeJoyPtr === null || e.pointerId === activeJoyPtr)) endJoy(e);
  if(activeDir && (activeDpadPtr === null || e.pointerId === activeDpadPtr)) forceReleaseControls();
});
window.addEventListener('pointercancel', forceReleaseControls);
window.addEventListener('touchend', (e)=>{ if((jAct || activeDir) && (!e.touches || e.touches.length===0)) forceReleaseControls(); }, {passive:true});
window.addEventListener('touchcancel', forceReleaseControls, {passive:true});
window.addEventListener('blur', forceReleaseControls);
window.addEventListener('pagehide', forceReleaseControls);
document.addEventListener('visibilitychange', ()=>{
  if(document.hidden){
    forceReleaseControls();
    if(mtxRaf){ cancelAnimationFrame(mtxRaf); mtxRaf = null; }
  } else {
    startMatrixLoop();
  }
});

function moveJoy(e, force=false){
  const dx = e.clientX - jCX, dy = e.clientY - jCY;
  const dist = Math.min(Math.hypot(dx, dy), jR), ang = Math.atan2(dy, dx);
  const kx = Math.cos(ang)*dist, ky = Math.sin(ang)*dist;
  joyKnob.style.transform = `translate(calc(-50% + ${kx}px),calc(-50% + ${ky}px))`;
  if(dist < 4){ sendDrive(0, 0, true); return; }
  const nx = kx / jR, ny = -ky / jR;
  const mag = Math.min(1, Math.hypot(nx, ny));
  const dir = (Math.abs(ny) < 0.15 || ny >= 0) ? 1 : -1;
  let l = 0, r = 0;
  if(Math.abs(nx) < 0.15){
    l = ny * maxSpeed;
    r = ny * maxSpeed;
  } else if(nx > 0){
    l = dir * mag * maxSpeed;
    r = 0;
  } else {
    l = 0;
    r = dir * mag * maxSpeed;
  }
  sendDrive(Math.max(-100, Math.min(100, l)), Math.max(-100, Math.min(100, r)), force);
}

function setInput(m){
  const ind = document.getElementById('sub-ind');
  if(ind) ind.style.transform = m === 'dpad' ? 'translateX(100%)' : 'translateX(0%)';
  document.getElementById('sub-joy').classList.toggle('active', m==='joy');
  document.getElementById('sub-dpad').classList.toggle('active', m==='dpad');
  document.getElementById('joy-wrap').style.display = (m==='joy')?'flex':'none';
  document.getElementById('dpad-wrap').style.display = (m==='dpad')?'flex':'none';
  forceReleaseControls();
}

function bindDpad(id, fn){
  const el = document.getElementById(id);
  const start = (e)=>{
    e.preventDefault(); vib(); el.classList.add('pressed'); activeDir = id; activeDpadPtr = e.pointerId;
    try{ el.setPointerCapture(e.pointerId); }catch(_){}
    const [l,r] = fn(); sendDrive(l,r,true);
    clearInterval(driveInt);
    driveInt = setInterval(()=>{ if(activeDir===id){ const [l2,r2]=fn(); sendDrive(l2,r2,true); } else clearInterval(driveInt); }, 150);
  };
  const stop = (e)=>{
    if(e && e.cancelable) e.preventDefault();
    if(activeDpadPtr !== null && e && e.pointerId !== undefined && e.pointerId !== activeDpadPtr) return;
    try{ if(e && e.pointerId !== undefined) el.releasePointerCapture(e.pointerId); }catch(_){}
    el.classList.remove('pressed');
    if(activeDir===id){ activeDpadPtr = null; stopMotorsOnly(); }
  };
  el.addEventListener('pointerdown', start);
  el.addEventListener('pointerup', stop);
  el.addEventListener('pointercancel', stop);
  el.addEventListener('lostpointercapture', ()=>{ el.classList.remove('pressed'); if(activeDir===id){ activeDpadPtr = null; stopMotorsOnly(); } });
  el.addEventListener('contextmenu', (e)=>{ e.preventDefault(); });
  el.addEventListener('selectstart', (e)=>{ e.preventDefault(); });
  el.addEventListener('pointerleave', (e)=>{
    if(e.pointerType === 'touch') return;
    try{ if(el.hasPointerCapture && el.hasPointerCapture(e.pointerId)) return; }catch(_){}
    stop(e);
  });
}
bindDpad('b-fwd',   ()=>[maxSpeed, maxSpeed]);
bindDpad('b-rev',   ()=>[-maxSpeed,-maxSpeed]);
bindDpad('b-left',  ()=>[0, maxSpeed]);
bindDpad('b-right', ()=>[maxSpeed, 0]);
document.getElementById('b-stop').addEventListener('click', emergencyStop);

// Optional Desktop Keyboard Driving
const keysDown = new Set();
function applyKeys(){
  const fwd = keysDown.has('w')||keysDown.has('arrowup');
  const rev = keysDown.has('s')||keysDown.has('arrowdown');
  const lft = keysDown.has('a')||keysDown.has('arrowleft');
  const rgt = keysDown.has('d')||keysDown.has('arrowright');
  const thr = (fwd?1:0) - (rev?1:0);
  const str = (rgt?1:0) - (lft?1:0);
  if(thr===0 && str===0){
    if(keyDriving){ keyDriving = false; stopMotorsOnly(); }
    return;
  }
  keyDriving = true;
  const dir = thr !== 0 ? thr : 1;
  let l = 0, r = 0;
  if(str > 0){ l = dir * maxSpeed; r = 0; }
  else if(str < 0){ l = 0; r = dir * maxSpeed; }
  else { l = thr * maxSpeed; r = thr * maxSpeed; }
  sendDrive(Math.max(-100, Math.min(100, l)), Math.max(-100, Math.min(100, r)), true);
}
window.addEventListener('keydown', (e)=>{
  if(['INPUT','SELECT','TEXTAREA'].includes(e.target.tagName)) return;
  if(e.code==='Space'){ e.preventDefault(); emergencyStop(); return; }
  const k = e.key.toLowerCase();
  if(['w','a','s','d','arrowup','arrowdown','arrowleft','arrowright'].includes(k)){
    e.preventDefault();
    if(!keysDown.has(k)){ keysDown.add(k); applyKeys(); }
  }
});
window.addEventListener('keyup', (e)=>{
  const k = e.key.toLowerCase();
  if(keysDown.delete(k)) applyKeys();
});

function setSpeed(v){
  maxSpeed = v;
  document.getElementById('spd-lbl').innerText = v + '%';
  [25,40,65,100].forEach(s=>document.getElementById('sp-'+s)?.classList.toggle('active', s===v));
  vib(15);
  updateWpUi();
}

function dispatchHttpDrive(tl, tr){
  if(!jAct && !activeDir && !keyDriving && (tl !== 0 || tr !== 0)) return;
  const seq = ++driveSeq;
  driveInFlight = true;
  driveAbort = (typeof AbortController !== 'undefined') ? new AbortController() : null;
  const opts = driveAbort ? {signal: driveAbort.signal} : {};
  fetch(`/api/drive?left=${tl}&right=${tr}&sid=${driveSid}&seq=${seq}`, opts).catch(()=>{}).finally(()=>{
    driveInFlight = false;
    if(pendingHttpDrive && (jAct || activeDir || keyDriving)){
      const nxt = pendingHttpDrive; pendingHttpDrive = null;
      dispatchHttpDrive(nxt.l, nxt.r);
    } else pendingHttpDrive = null;
  });
}

function sendDrive(l, r, force=false){
  const tl = Math.round(l), tr = Math.round(r), now = Date.now();
  curL = tl; curR = tr;
  updateThrusterBars(tl, tr);
  if(!force && tl===lastSentL && tr===lastSentR && (now-lastTxMs < 300)) return;
  if(!force && (now-lastTxMs < 75)) return;
  lastSentL = tl; lastSentR = tr; lastTxMs = now;
  if(ws && wsOk && ws.readyState === 1){
    ws.send(JSON.stringify({op:'drive', l:tl, r:tr, estop:0, sid:driveSid, seq:++driveSeq}));
    return;
  }
  if(driveInFlight){ pendingHttpDrive = {l:tl, r:tr}; return; }
  dispatchHttpDrive(tl, tr);
}
function stopMotorsOnly(){
  clearInterval(driveInt); driveInt = null; activeDir = null; activeDpadPtr = null; keyDriving = false;
  pendingHttpDrive = null;
  if(driveAbort){ try{ driveAbort.abort(); }catch(_){} driveAbort = null; }
  driveInFlight = false;
  curL = curR = lastSentL = lastSentR = 0; lastTxMs = Date.now();
  updateThrusterBars(0, 0);
  const seq = ++driveSeq;
  sendJson({op:'drive', l:0, r:0, estop:0, sid:driveSid, seq}, `/api/drive?left=0&right=0&sid=${driveSid}&seq=${seq}`);
}
function emergencyStop(){
  vib(60); keysDown.clear();
  clearInterval(driveInt); driveInt = null; activeDir = null; activeDpadPtr = null; keyDriving = false;
  resetJoyVisual();
  document.querySelectorAll('.btn-dp.pressed').forEach(b=>b.classList.remove('pressed'));
  pendingHttpDrive = null;
  if(driveAbort){ try{ driveAbort.abort(); }catch(_){} driveAbort = null; }
  driveInFlight = false;
  curL = curR = lastSentL = lastSentR = 0; lastTxMs = Date.now();
  updateThrusterBars(0, 0);
  const seq = ++driveSeq;
  sendJson({op:'drive', l:0, r:0, estop:1, sid:driveSid, seq}, `/api/stop?sid=${driveSid}&seq=${seq}`);
  toast('ALL-STOP SENT');
}

// ── Modes, Failsafes, Helm Assist & Compass Calibration ──────────────
function resumeManual(){
  vib(20);
  sendJson({op:'mode', mode:'manual'}, '/api/rth/cancel');
  if(lastTlm.fs_reason) fsBannerAckReason = lastTlm.fs_reason;
  toast('Manual Helm Active');
}
function pingIdle(){
  vib(15);
  sendJson({op:'mode', mode:'ping_idle'}, '/api/failsafe/ping');
  if(idleRthS > 0){ idleRemS = idleRthS; lastIdleSyncMs = Date.now(); renderIdleHud(); }
  toast("Idle RTH Timer Reset");
}
function setIdlePreset(s){
  idleRthS = s;
  document.querySelectorAll('.fs-id').forEach(b=>b.classList.toggle('act', Number(b.dataset.s)===s));
  sendJson({op:'failsafe', idle_s:s}, `/api/failsafe?idle_s=${s}`);
  renderIdleHud();
  toast(s>0 ? `Idle Auto-RTH: ${Math.round(s/60)}m` : 'Idle Auto-RTH: OFF');
}
function setVbatPreset(v){
  document.getElementById('in-vbat-v').value = v;
  const mv = v > 0 ? Math.round(v*1000) : 0;
  sendJson({op:'failsafe', vbat_mv:mv}, `/api/failsafe?vbat_mv=${mv}`);
  toast(v>0 ? `Low-Batt RTH: ${v}V` : 'Low-Batt RTH: OFF');
}
function sendFsFlag(key, val){
  const v = val ? 1 : 0;
  if(key==='mission_rth'){ missionRth = !!val; document.getElementById('chk-mis-rth').checked = missionRth; updateWpUi(); }
  if(key==='mission_loop'){ missionLoop = !!val; document.getElementById('chk-mis-loop').checked = missionLoop; updateWpUi(); }
  const obj = {op:'failsafe'}; obj[key] = v;
  sendJson(obj, `/api/failsafe?${key}=${v}`);
}
function sendFailsafe(){
  const linkS = Math.max(0, Math.min(600, Math.round(parseFloat(document.getElementById('in-link-s').value || '60'))));
  const vbatV = Math.max(0, Math.min(30, parseFloat(document.getElementById('in-vbat-v').value || '0')));
  const vbatMv = vbatV > 0 ? Math.round(vbatV * 1000) : 0;
  const trim = Math.max(-20, Math.min(20, Math.round(parseFloat(document.getElementById('in-trim').value || '0'))));
  const autoHome = document.getElementById('chk-auto-home').checked ? 1 : 0;
  const misRth = document.getElementById('chk-fs-mrth').checked ? 1 : 0;
  const misLoop = document.getElementById('chk-fs-loop').checked ? 1 : 0;
  const gpsHold = document.getElementById('chk-gps-hold').checked ? 1 : 0;
  missionRth = !!misRth; missionLoop = !!misLoop;
  document.getElementById('chk-mis-rth').checked = missionRth;
  document.getElementById('chk-mis-loop').checked = missionLoop;

  const obj = {op:'failsafe', idle_s:idleRthS, link_s:linkS, vbat_mv:vbatMv, trim, auto_home:autoHome, mission_rth:misRth, mission_loop:misLoop, gps_loss_hold:gpsHold};
  const url = `/api/failsafe?idle_s=${idleRthS}&link_s=${linkS}&vbat_mv=${vbatMv}&trim=${trim}&auto_home=${autoHome}&mission_rth=${misRth}&mission_loop=${misLoop}&gps_loss_hold=${gpsHold}`;
  sendJson(obj, url);
  updateWpUi();
  toast('Failsafe Config Sent');
}
function previewTrim(v){
  document.getElementById('trim-val').innerText = (v>0?'+':'') + v;
}
function applyTrim(v){
  curTrim = Math.max(-20, Math.min(20, Math.round(Number(v)||0)));
  document.getElementById('in-trim').value = curTrim;
  previewTrim(curTrim);
  sendJson({op:'mode', mode:'trim', val:curTrim, trim:curTrim}, `/api/trim?val=${curTrim}`);
  toast(`Steering Trim: ${curTrim>0?'+':''}${curTrim}`);
}
function setCurHdgInput(){
  const h = lastTlm.fused_heading_deg !== undefined ? lastTlm.fused_heading_deg : (lastTlm.heading_deg || 0);
  document.getElementById('in-hdg').value = Math.round(h);
}
function cmdHdgHold(){
  vib(20);
  const deg = parseFloat(document.getElementById('in-hdg').value);
  const d = Number.isFinite(deg) ? deg : -1;
  sendJson({op:'mode', mode:'hdg_hold', deg:d, lat:d, param:maxSpeed, speed:maxSpeed}, `/api/hdg_hold?deg=${d}&speed=${maxSpeed}`);
  toast(d<0 ? `Holding Current Hdg @ ${maxSpeed}%` : `Holding ${d}\u00b0 @ ${maxSpeed}%`);
}
function quickHdgHold(){
  if(lastTlm.extra_mode === 'hdg_hold'){ resumeManual(); return; }
  vib(20);
  sendJson({op:'mode', mode:'hdg_hold', deg:-1, lat:-1, param:maxSpeed, speed:maxSpeed}, `/api/hdg_hold?deg=-1&speed=${maxSpeed}`);
  toast(`Heading Hold @ ${maxSpeed}%`);
}
function cmdCruise(){
  vib(20);
  sendJson({op:'mode', mode:'cruise', param:maxSpeed, speed:maxSpeed}, `/api/cruise?speed=${maxSpeed}`);
  toast(`Straight Cruise @ ${maxSpeed}%`);
}
function cmdOrbit(target){
  vib(20);
  const r = Math.max(2, Math.min(100, Math.round(parseFloat(document.getElementById('in-orbit-r').value || '8'))));
  const pt = (target==='home' && homePt) ? homePt : (vessel || homePt || {lat:0,lon:0});
  if(pt.lat || pt.lon){ orbitPt = {lat:pt.lat, lon:pt.lon}; orbitRadM = r; }
  sendJson({op:'mode', mode:'orbit', lat:pt.lat, lon:pt.lon, param:r, radius:r, speed:maxSpeed}, `/api/orbit?lat=${pt.lat}&lon=${pt.lon}&radius=${r}&speed=${maxSpeed}`);
  toast(`Orbit ${target==='home'?'Home':'Here'} (R=${r}m)`);
}

function switchRadioLink(mode, localOnly){
  vib(25);
  const label = mode === 'lora' ? 'LoRa' : 'ESP-NOW';
  toast(localOnly ? `Switching Remote -> ${label}...` : `Switching Boat & Remote -> ${label}...`);
  fetch(`/api/link?mode=${encodeURIComponent(mode)}&local_only=${localOnly?1:0}`)
    .then(r=>r.json())
    .then(d=>{
      if(!d || !d.ok){
        toast((d && d.error) ? d.error : 'Link switch failed');
        return;
      }
      if(d.status === 'switched_local'){
        toast(`Remote switched to ${label}`);
      } else if(d.status === 'already_active'){
        toast(`Already on ${label}`);
      } else {
        toast(`Commanded Boat -> ${label} (waiting ACK)`);
      }
    })
    .catch(()=>{ toast('Link switch request failed'); });
}

function sendMode(mode){
  vib(25);
  if(mode==='sethome'){
    const lat = vessel ? vessel.lat : 0, lon = vessel ? vessel.lon : 0;
    sendJson({op:'mode', mode:'sethome', lat, lon}, lat?`/api/home/set?lat=${lat}&lon=${lon}`:'/api/home/set');
    toast('Home Set Command Sent');
    return;
  }
  if(mode==='loiter'){
    const r = parseFloat(document.getElementById('in-loiter-r').value || 2);
    const lat = vessel ? vessel.lat : 0, lon = vessel ? vessel.lon : 0;
    sendJson({op:'mode', mode:'loiter', lat, lon, param:r}, `/api/loiter?radius=${r}&lat=${lat}&lon=${lon}`);
    toast(`Anchor Dropped (${r}m)`);
    return;
  }
  if(mode==='fence_on'){
    const r = parseFloat(document.getElementById('in-fence-r').value || 60);
    const pt = homePt || vessel || {lat:0, lon:0};
    sendJson({op:'mode', mode:'fence_on', lat:pt.lat, lon:pt.lon, param:r}, `/api/geofence/set?lat=${pt.lat}&lon=${pt.lon}&radius=${r}`);
    toast(`Geofence Armed (${r}m)`);
    return;
  }
  if(mode==='fence_off'){
    sendJson({op:'mode', mode:'fence_off'}, '/api/geofence/off');
    toast('Geofence Disarmed');
    return;
  }
  if(mode==='wp_clear'){
    missionWps = []; inspIdx = -1; closeWpInspect(); updateWpUi();
    sendJson({op:'mode', mode:'wp_clear'}, '/api/waypoints/clear');
    toast('Boat Waypoints Cleared');
    return;
  }
  if(mode==='rth'){
    if(!lastTlm.home_set){
      toast('Home not set — wait for Auto-Home or tap SET HOME');
    } else {
      toast('Return-To-Home Requested');
    }
    sendJson({op:'mode', mode:'rth'}, '/api/rth');
    return;
  }
  sendJson({op:'mode', mode}, '/api/rth/cancel');
}

// ── Waypoint Mission Drawer, Patterns & Presets ──────────────────────
function syncMissionFlags(){
  missionRth = document.getElementById('chk-mis-rth').checked;
  missionLoop = document.getElementById('chk-mis-loop').checked;
  document.getElementById('chk-fs-mrth').checked = missionRth;
  document.getElementById('chk-fs-loop').checked = missionLoop;
  updateWpUi();
}
function sendMission(){
  if(missionWps.length===0){ toast('Add waypoints first (Map/Radar pin or Pattern)'); return; }
  vib(35);
  missionRth = document.getElementById('chk-mis-rth').checked;
  missionLoop = document.getElementById('chk-mis-loop').checked;
  if(ws && wsOk && ws.readyState===1){
    ws.send(JSON.stringify({op:'mission', wps: missionWps, rth_end: missionRth?1:0, loop: missionLoop?1:0}));
  } else {
    fetch('/api/waypoints/clear').then(async(r0)=>{
      if(!r0.ok) throw new Error('clear failed');
      for(let i=0;i<missionWps.length;i++){
        const ri = await fetch(`/api/waypoints/add?lat=${missionWps[i].lat}&lon=${missionWps[i].lon}&idx=${i}&total=${missionWps.length}`);
        if(!ri.ok) throw new Error(`wp ${i+1} failed`);
      }
      const rs = await fetch(`/api/waypoints/start?rth_end=${missionRth?1:0}&loop=${missionLoop?1:0}`);
      if(!rs.ok) throw new Error('start failed');
    }).catch((err)=>{ toast(`Upload failed: ${err && err.message ? err.message : 'network error'}`); });
  }
  wpTapMode = false;
  document.getElementById('fab-wp').classList.remove('on');
  setView('map');
  updateWpUi();
  toast(`Uploading ${missionWps.length} WPs...`);
}
function startTapBuild(){
  wpTapMode = true;
  document.getElementById('fab-wp').classList.add('on');
  setView('map');
  updateWpUi();
  toast('Tap Map or Radar to place WPs');
}
function toggleWpTap(){
  wpTapMode = !wpTapMode;
  document.getElementById('fab-wp').classList.toggle('on', wpTapMode);
  updateWpUi();
  if(wpTapMode) toast('Tap Map/Radar to place WPs');
}
function addWpPoint(lat, lon){
  if(missionWps.length >= MAX_WPS){ toast(`Max ${MAX_WPS} waypoints reached`); return false; }
  missionWps.push({lat:Number(lat.toFixed(7)), lon:Number(lon.toFixed(7))});
  vib(18);
  updateWpUi();
  return true;
}
function addBoatWp(){
  if(!vessel){ toast('Waiting for Boat GPS fix'); return; }
  if(addWpPoint(vessel.lat, vessel.lon)) toast(`Added Boat Pos as W${missionWps.length}`);
}
function addPhoneGpsWp(){
  if(!navigator.geolocation){ toast('Phone GPS not supported'); return; }
  navigator.geolocation.getCurrentPosition((pos)=>{
    phonePt = {lat:pos.coords.latitude, lon:pos.coords.longitude};
    if(addWpPoint(phonePt.lat, phonePt.lon)){
      if(lMap && !vessel && !homePt) lMap.setView([phonePt.lat, phonePt.lon], 18);
      toast(`Added Phone GPS as W${missionWps.length}`);
    }
  }, ()=>{
    toast('Phone GPS blocked/unavailable (HTTP/permission)');
  }, {enableHighAccuracy:true, timeout:6000, maximumAge:5000});
}
function addManualWp(){
  const la = parseFloat(document.getElementById('wp-in-lat').value);
  const lo = parseFloat(document.getElementById('wp-in-lon').value);
  if(!Number.isFinite(la)||!Number.isFinite(lo)||Math.abs(la)>90||Math.abs(lo)>180||(Math.abs(la)<0.0001&&Math.abs(lo)<0.0001)){
    toast('Enter valid Lat & Lon'); return;
  }
  if(addWpPoint(la, lo)) toast(`Added W${missionWps.length}`);
}
function undoWp(){
  if(missionWps.length===0) return;
  missionWps.pop();
  if(inspIdx >= missionWps.length) closeWpInspect();
  updateWpUi();
}
function clearAllWps(){
  missionWps = []; inspIdx = -1; closeWpInspect(); updateWpUi();
  sendJson({op:'mode', mode:'wp_clear'}, '/api/waypoints/clear');
  toast('Waypoints Cleared');
}
function delWp(i){
  if(i<0 || i>=missionWps.length) return;
  missionWps.splice(i, 1);
  if(inspIdx===i) closeWpInspect();
  else if(inspIdx > i) inspIdx--;
  updateWpUi();
}
function moveWp(i, dir){
  const j = i + dir;
  if(i<0 || j<0 || i>=missionWps.length || j>=missionWps.length) return;
  const t = missionWps[i]; missionWps[i] = missionWps[j]; missionWps[j] = t;
  if(inspIdx===i) inspIdx = j;
  updateWpUi();
  if(inspIdx >= 0) showWpInspect(inspIdx);
}
function showWpInspect(i){
  if(i<0 || i>=missionWps.length) return;
  inspIdx = i;
  const wp = missionWps[i];
  const prev = i>0 ? missionWps[i-1] : (vessel || homePt);
  const dPrev = prev ? havM(prev.lat, prev.lon, wp.lat, wp.lon).toFixed(1)+'m' : '--';
  const dBoat = vessel ? havM(vessel.lat, vessel.lon, wp.lat, wp.lon).toFixed(1)+'m' : '--';
  document.getElementById('wi-title').innerText = `WP W${i+1} / ${missionWps.length}`;
  document.getElementById('wi-info').innerText = `${wp.lat.toFixed(6)}, ${wp.lon.toFixed(6)}\nLeg: ${dPrev} | Boat: ${dBoat}`;
  document.getElementById('wp-inspect').style.display = 'flex';
  renderRadar();
}
function closeWpInspect(){
  inspIdx = -1;
  document.getElementById('wp-inspect').style.display = 'none';
  renderRadar();
}
function orbitInspWp(){
  if(inspIdx<0 || inspIdx>=missionWps.length) return;
  const wp = missionWps[inspIdx];
  const r = Math.max(2, Math.min(100, Math.round(parseFloat(document.getElementById('in-orbit-r').value || '8'))));
  orbitPt = {lat:wp.lat, lon:wp.lon}; orbitRadM = r;
  sendJson({op:'mode', mode:'orbit', lat:wp.lat, lon:wp.lon, param:r, radius:r, speed:maxSpeed}, `/api/orbit?lat=${wp.lat}&lon=${wp.lon}&radius=${r}&speed=${maxSpeed}`);
  toast(`Orbiting W${inspIdx+1} (R=${r}m)`);
}

function calcRouteStats(){
  let distM = 0;
  if(missionWps.length > 0){
    const orig = vessel || homePt;
    if(orig) distM += havM(orig.lat, orig.lon, missionWps[0].lat, missionWps[0].lon);
    for(let i=1;i<missionWps.length;i++){
      distM += havM(missionWps[i-1].lat, missionWps[i-1].lon, missionWps[i].lat, missionWps[i].lon);
    }
    if(missionLoop && missionWps.length > 1){
      distM += havM(missionWps[missionWps.length-1].lat, missionWps[missionWps.length-1].lon, missionWps[0].lat, missionWps[0].lon);
    } else if(missionRth && homePt){
      distM += havM(missionWps[missionWps.length-1].lat, missionWps[missionWps.length-1].lon, homePt.lat, homePt.lon);
    }
  }
  const mps = Math.max(0.5, 1.5 * (maxSpeed / 100));
  const sec = Math.round(distM / mps);
  const eta = `${Math.floor(sec/60)}:${String(sec%60).padStart(2,'0')}`;
  return {distM, eta};
}
function renderWpList(){
  const list = document.getElementById('wp-list');
  if(!list) return;
  if(missionWps.length===0){
    list.innerHTML = '<div class="nstat">No waypoints yet. Tap Map/Radar pin or generate a pattern.</div>';
    return;
  }
  let html = '';
  for(let i=0;i<missionWps.length;i++){
    const wp = missionWps[i];
    const prev = i>0 ? missionWps[i-1] : (vessel || homePt);
    const leg = prev ? havM(prev.lat, prev.lon, wp.lat, wp.lon).toFixed(0)+'m' : '--';
    html += `<div class="wp-row ${i===inspIdx?'sel':''}">
      <div><span class="wp-tag">W${i+1}</span> ${wp.lat.toFixed(5)},${wp.lon.toFixed(5)} <span style="color:var(--ink3);">+${leg}</span></div>
      <div class="nrow" style="gap:2px;">
        <button class="btn-xs" onclick="moveWp(${i},-1)">&#9650;</button>
        <button class="btn-xs" onclick="moveWp(${i},1)">&#9660;</button>
        <button class="btn-xs" onclick="focusWp(${i})">&#9678;</button>
        <button class="btn-xs" style="color:var(--bad-txt);" onclick="delWp(${i})">&#10005;</button>
      </div>
    </div>`;
  }
  list.innerHTML = html;
}
function focusWp(i){
  if(i<0 || i>=missionWps.length) return;
  setView('map');
  const wp = missionWps[i];
  if(curLayer==='radar'){
    const ref = getMapRef();
    if(ref){
      const cosLat = Math.max(0.01, Math.cos(ref.lat*Math.PI/180));
      panX = -(wp.lon - ref.lon)*111320*cosLat*rZoom;
      panY = (wp.lat - ref.lat)*111132*rZoom;
    }
  } else if(lMap){
    lMap.setView([wp.lat, wp.lon], Math.max(lMap.getZoom(), 18));
  }
  showWpInspect(i);
}
function updateWpUi(){
  const st = calcRouteStats();
  document.getElementById('mis-cnt').innerText = `(${missionWps.length})`;
  document.getElementById('wp-route-stat').innerText = `${missionWps.length}/${MAX_WPS} | ${st.distM.toFixed(0)}m | ETA ${st.eta}`;
  document.getElementById('wq-stat').innerText = `${wpTapMode?'TAP TO ADD | ':''}${missionWps.length} WPs · ${st.distM.toFixed(0)}m · ETA ${st.eta}`;
  document.getElementById('wp-quick').style.display = (wpTapMode || missionWps.length>0) ? 'flex' : 'none';
  if(curView==='mission') renderWpList();
  renderRadar(); updateLeaflet();
}

// ── Pattern Generator (Equirectangular Offset) ───────────────────────
function offsetLL(lat, lon, nM, eM){
  const cosLat = Math.max(0.01, Math.cos(lat*Math.PI/180));
  return { lat: Number((lat + nM/111132).toFixed(7)), lon: Number((lon + eM/(111320*cosLat)).toFixed(7)) };
}
function stepBearing(lat, lon, brgDeg, distM){
  const r = brgDeg * Math.PI / 180;
  return offsetLL(lat, lon, Math.cos(r)*distM, Math.sin(r)*distM);
}
function useBoatHdgPat(){
  const h = lastTlm.fused_heading_deg !== undefined ? lastTlm.fused_heading_deg : (lastTlm.heading_deg || 0);
  document.getElementById('pat-brg').value = Math.round(h);
}
function genPattern(replace){
  const refSel = document.getElementById('pat-ref').value;
  let orig = null;
  if(refSel==='boat') orig = vessel || homePt;
  else if(refSel==='home') orig = homePt || vessel;
  else orig = getMapRef();
  if(!orig){ toast('No GPS / Home / Map Center available yet'); return; }

  const typ = document.getElementById('pat-type').value;
  const len = Math.max(5, Math.min(400, parseFloat(document.getElementById('pat-len').value || '30')));
  const wid = Math.max(5, Math.min(400, parseFloat(document.getElementById('pat-wid').value || '20')));
  const brg = parseFloat(document.getElementById('pat-brg').value || '0');
  const cnt = Math.max(2, Math.min(16, Math.round(parseFloat(document.getElementById('pat-cnt').value || '6'))));

  const pts = [];
  if(typ==='line'){
    pts.push(stepBearing(orig.lat, orig.lon, brg, len));
    pts.push({lat:Number(orig.lat.toFixed(7)), lon:Number(orig.lon.toFixed(7))});
  } else if(typ==='box'){
    const passes = Math.max(2, Math.min(10, cnt));
    const rad = brg * Math.PI / 180;
    const fN = Math.cos(rad), fE = Math.sin(rad);
    const rN = -Math.sin(rad), rE = Math.cos(rad);
    for(let p=0;p<passes;p++){
      const sOff = passes>1 ? ((p/(passes-1)) - 0.5) * wid : 0;
      const a = offsetLL(orig.lat, orig.lon, sOff*rN + (p%2===0?0:len)*fN, sOff*rE + (p%2===0?0:len)*fE);
      const b = offsetLL(orig.lat, orig.lon, sOff*rN + (p%2===0?len:0)*fN, sOff*rE + (p%2===0?len:0)*fE);
      pts.push(a, b);
    }
  } else {
    for(let i=0;i<cnt;i++){
      const a = (brg + i*(360/cnt)) % 360;
      pts.push(stepBearing(orig.lat, orig.lon, a, len));
    }
  }

  if(replace) missionWps = [];
  let added = 0;
  for(const p of pts){
    if(missionWps.length >= MAX_WPS) break;
    missionWps.push(p); added++;
  }
  updateWpUi();
  toast(`Generated ${added} WPs (${typ})`);
}

// ── LocalStorage Mission Presets ─────────────────────────────────────
function readPresets(){
  try{ return JSON.parse(localStorage.getItem(PRESET_KEY) || '[]'); }catch(_){ return []; }
}
function writePresets(arr){
  try{ localStorage.setItem(PRESET_KEY, JSON.stringify(arr)); }catch(_){}
}
function refreshPresetSelect(){
  const sel = document.getElementById('pre-sel');
  if(!sel) return;
  const arr = readPresets();
  sel.innerHTML = arr.length ? arr.map((p,i)=>`<option value="${i}">${p.name} (${p.wps.length} WPs)</option>`).join('') : '<option value="-1">-- No saved presets --</option>';
}
function savePreset(){
  if(missionWps.length===0){ toast('No waypoints to save'); return; }
  const name = (document.getElementById('pre-name').value || '').trim() || ('Route ' + new Date().toLocaleTimeString().slice(0,5));
  const arr = readPresets().filter(p=>p.name !== name);
  arr.unshift({name, rth_end:missionRth, loop:missionLoop, wps:missionWps});
  if(arr.length > 16) arr.pop();
  writePresets(arr);
  document.getElementById('pre-name').value = '';
  refreshPresetSelect();
  toast(`Saved "${name}"`);
}
function loadPreset(){
  const idx = parseInt(document.getElementById('pre-sel').value, 10);
  const arr = readPresets();
  if(!Number.isFinite(idx) || idx<0 || idx>=arr.length) return;
  const p = arr[idx];
  missionWps = (p.wps||[]).slice(0, MAX_WPS);
  missionRth = p.rth_end !== undefined ? !!p.rth_end : true;
  missionLoop = !!p.loop;
  document.getElementById('chk-mis-rth').checked = missionRth;
  document.getElementById('chk-mis-loop').checked = missionLoop;
  updateWpUi();
  toast(`Loaded "${p.name}"`);
}
function delPreset(){
  const idx = parseInt(document.getElementById('pre-sel').value, 10);
  const arr = readPresets();
  if(!Number.isFinite(idx) || idx<0 || idx>=arr.length) return;
  const rm = arr.splice(idx, 1)[0];
  writePresets(arr);
  refreshPresetSelect();
  toast(`Deleted "${rm.name}"`);
}

// ── Compass Calibration ──────────────────────────────────────────────
function toggleSpinCal(){
  calSpinning = !calSpinning;
  const b = document.getElementById('b-spin');
  b.innerText = calSpinning ? '1. Finish & Save 360' : '1. Start 360 Spin';
  b.classList.toggle('ok', calSpinning);
  calCmd(calSpinning ? 'start' : 'stop', 0);
}
function alignBow(){
  const raw = parseFloat(document.getElementById('in-bow').value);
  const v = Number.isFinite(raw) ? raw : 0;
  const st = document.getElementById('cal-stat');
  if(st) st.innerText = `Aligning boat front to ${v.toFixed(1)} deg...`;
  calCmd('align', v);
}
function calCmd(cmd, val){
  vib(20);
  const url = `/api/compass/calibrate?cmd=${encodeURIComponent(cmd)}&target=${encodeURIComponent(val)}&val=${encodeURIComponent(val)}`;
  fetch(url).then(r => r.json()).then(d => {
    const st = document.getElementById('cal-stat');
    if(!st || !d) return;
    if(d.status === 'error' || d.ok === false){
      st.innerText = `Cal error (${cmd}): ${d.message || 'failed'}`;
    } else if(cmd === 'align'){
      st.innerText = `Front aligned -> ${Number(d.new_heading_deg||0).toFixed(1)} deg | BowOff: ${d.heading_offset} deg | Inv: ${d.invert}`;
    } else if(cmd === 'invert'){
      st.innerText = `CW/CCW flipped (Inv: ${d.invert}) | Hdg: ${Number(d.new_heading_deg||0).toFixed(1)} deg`;
    } else if(cmd === 'reset'){
      st.innerText = `Cal reset (Inv: ${d.invert}) | BowOff: ${d.heading_offset} deg`;
    } else if(d.heading_deg != null){
      const c = d.calibration || {};
      st.innerText = `Hdg: ${Number(d.heading_deg).toFixed(1)} deg | BowOff: ${d.heading_offset} deg | Inv: ${d.invert} | Off:(${c.offset_x||0},${c.offset_y||0}) Smp:${d.samples||0}`;
    }
  }).catch(() => {
    sendJson({op:'cal', cmd, val}, url);
  });
}

// ── Geometry & Telemetry Handler ─────────────────────────────────────
function havM(la1,lo1,la2,lo2){
  const R=6371000, dLa=(la2-la1)*Math.PI/180, dLo=(lo2-lo1)*Math.PI/180;
  const a=Math.sin(dLa/2)**2+Math.cos(la1*Math.PI/180)*Math.cos(la2*Math.PI/180)*Math.sin(dLo/2)**2;
  return R*2*Math.atan2(Math.sqrt(a),Math.sqrt(1-a));
}
function fmtMMSS(sec){
  const s = Math.max(0, Math.round(sec));
  return `${String(Math.floor(s/60)).padStart(2,'0')}:${String(s%60).padStart(2,'0')}`;
}
function renderIdleHud(){
  const pil = document.getElementById('ind-idle');
  const txt = document.getElementById('fs-idle-txt');
  const bar = document.getElementById('fs-idle-bar');
  if(idleRthS <= 0){
    pil.innerText = 'IDLE OFF'; pil.className = 'pill';
    txt.innerText = 'OFF'; bar.style.width = '0%'; bar.className = 'fs-fill';
    return;
  }
  const rem = Math.max(0, Math.min(idleRthS, idleRemS));
  const ms = fmtMMSS(rem);
  pil.innerText = 'IDLE ' + ms;
  txt.innerText = ms;
  const pct = Math.max(0, Math.min(100, (rem / idleRthS) * 100));
  bar.style.width = pct + '%';

  const idleRthTripped = !!lastTlm.rth_active && (lastTlm.fs_reason === 'idle_timeout' || rem === 0);
  if(idleRthTripped){
    pil.className = 'pill pulse';
    bar.className = 'fs-fill bad';
  } else if(rem < 60){
    pil.className = 'pill warn';
    bar.className = 'fs-fill warn';
  } else {
    pil.className = 'pill info';
    bar.className = 'fs-fill';
  }
}

setInterval(()=>{
  if(lastTlm.link_ok && idleRthS > 0 && idleRemS > 0 && !lastTlm.rth_active){
    const elap = (Date.now() - lastIdleSyncMs) / 1000;
    if(elap >= 1){
      idleRemS = Math.max(0, idleRemS - Math.floor(elap));
      lastIdleSyncMs = Date.now();
      renderIdleHud();
    }
  }
}, 1000);

function wifiConnect(){
  const ssid = (document.getElementById('in-sta-ssid').value || '').trim();
  const pass = document.getElementById('in-sta-pass').value || '';
  if(!ssid){ toast('Enter Wi-Fi SSID'); return; }
  toast(`Connecting to ${ssid}...`);
  fetch(`/api/wifi?ssid=${encodeURIComponent(ssid)}&pass=${encodeURIComponent(pass)}`)
    .then(r=>r.json()).then(d=>{
      if(d && d.ok) toast('Wi-Fi saved, connecting...');
      else toast((d && d.error) ? d.error : 'Wi-Fi save failed');
    }).catch(()=>toast('Wi-Fi request failed'));
}
function wifiDisconnect(){
  toast('Disconnecting Wi-Fi STA...');
  fetch('/api/wifi?clear=1').then(r=>r.json()).then(()=>{
    const st = document.getElementById('sta-stat');
    const lr = document.getElementById('sta-link-row');
    if(st){ st.innerText='Disconnected'; st.style.color='var(--ink3)'; }
    if(lr) lr.style.display='none';
  }).catch(()=>{});
}
function handleTelemetry(g){
  lastTlm = g;
  const staStat = document.getElementById('sta-stat');
  const staRow  = document.getElementById('sta-link-row');
  const staLnk  = document.getElementById('sta-ip-lnk');
  const ssidIn  = document.getElementById('in-sta-ssid');
  if(ssidIn && !ssidIn.value && g.sta_ssid && document.activeElement !== ssidIn) ssidIn.value = g.sta_ssid;
  if(staStat){
    if(g.sta_connected && g.sta_ip){
      staStat.innerText = `Connected (${g.sta_ssid || 'Wi-Fi'})`;
      staStat.style.color = 'var(--ok-txt)';
      if(staLnk){ staLnk.innerText = 'http://' + g.sta_ip; staLnk.href = 'http://' + g.sta_ip; }
      if(staRow) staRow.style.display = 'block';
    } else if(g.sta_ssid){
      staStat.innerText = `Connecting to ${g.sta_ssid}...`;
      staStat.style.color = 'var(--warn-txt)';
      if(staRow) staRow.style.display = 'none';
    } else {
      staStat.innerText = 'Disconnected';
      staStat.style.color = 'var(--ink3)';
      if(staRow) staRow.style.display = 'none';
    }
  }
  const badge = document.getElementById('link-badge');
  if(g.link){
    badge.innerText = g.link;
    const lbl = document.getElementById('link-cur-lbl');
    if(lbl) lbl.innerText = g.link;
    const bL = document.getElementById('b-lnk-lora');
    const bE = document.getElementById('b-lnk-esp');
    if(bL) bL.classList.toggle('p', g.link === 'LORA');
    if(bE) bE.classList.toggle('ok', g.link === 'ESP-NOW');
  }

  const lOk = !!g.link_ok;
  document.getElementById('ind-link').className = 'pill ' + (lOk?'on':'bad');
  document.getElementById('ind-gps').className  = 'pill ' + (g.fix?'on':'');
  document.getElementById('ind-mag').className  = 'pill ' + (g.compass_ok?'on':'');
  const batEl = document.getElementById('ind-bat');
  if(g.vbat && g.vbat > 0.5){ batEl.innerText = g.vbat.toFixed(1)+'V'; batEl.className='pill '+(g.vbat<10.8?'warn':'on'); }

  const hdg = (g.fused_heading_deg !== undefined) ? g.fused_heading_deg : (g.heading_deg || 0);
  document.getElementById('hud-hdg').innerText = Math.round(hdg) + '\u00b0';
  document.getElementById('hud-spd').innerText = (g.speed_kmph || 0).toFixed(1);

  let modeTxt = 'MANUAL';
  if(g.rth_active) modeTxt='RTH';
  else if(g.orbit_active || g.extra_mode==='orbit') modeTxt='ORBIT';
  else if(g.extra_mode==='hdg_hold') modeTxt=`HDG ${g.hold_hdg!==undefined?Math.round(g.hold_hdg)+'\u00b0':''}`;
  else if(g.extra_mode==='cruise') modeTxt='CRUISE';
  else if(g.loiter_active) modeTxt='ANCHOR';
  else if(g.mission_active){ const tot = g.wp_total||0; const cur = tot>0 ? Math.min((g.wp_idx||0)+1, tot) : 1; modeTxt=`WP ${cur}/${tot}`; }
  document.getElementById('hud-mode').innerText = modeTxt;
  document.getElementById('b-rth').classList.toggle('on', !!g.rth_active);
  document.getElementById('b-anc').classList.toggle('on', !!g.loiter_active);
  document.getElementById('b-hh').classList.toggle('on', g.extra_mode==='hdg_hold');

  const autoAct = !!g.rth_active || !!g.loiter_active || !!g.mission_active || !!g.orbit_active || (g.extra_mode && g.extra_mode!=='none');
  if(!jAct && !activeDir && !keyDriving && autoAct && g.left!==undefined && g.right!==undefined){
    updateThrusterBars(g.left, g.right);
  }

  if(g.idle_rth_s !== undefined && g.idle_rth_s !== prevFs.idle_rth_s){
    prevFs.idle_rth_s = g.idle_rth_s;
    idleRthS = Number(g.idle_rth_s);
    document.querySelectorAll('.fs-id').forEach(b=>b.classList.toggle('act', Number(b.dataset.s)===idleRthS));
  }
  if(g.idle_rem_s !== undefined){
    idleRemS = Number(g.idle_rem_s);
    lastIdleSyncMs = Date.now();
  }
  renderIdleHud();

  if(g.link_rth_s !== undefined && g.link_rth_s !== prevFs.link_rth_s){
    prevFs.link_rth_s = g.link_rth_s;
    if(document.activeElement !== document.getElementById('in-link-s')) document.getElementById('in-link-s').value = g.link_rth_s;
  }
  if(g.vbat_rth_mv !== undefined && g.vbat_rth_mv !== prevFs.vbat_rth_mv){
    prevFs.vbat_rth_mv = g.vbat_rth_mv;
    if(document.activeElement !== document.getElementById('in-vbat-v')){
      document.getElementById('in-vbat-v').value = g.vbat_rth_mv > 0 ? (g.vbat_rth_mv/1000).toFixed(1) : 0;
    }
  }
  if(g.link_rem_s !== undefined || g.link_rth_s !== undefined){
    const lr = g.link_rem_s !== undefined ? fmtMMSS(g.link_rem_s) : '--';
    document.getElementById('fs-link-txt').innerText = g.link_rth_s===0 ? 'OFF' : lr;
  }
  if(g.trim !== undefined && g.trim !== prevFs.trim && document.activeElement !== document.getElementById('in-trim')){
    prevFs.trim = g.trim;
    curTrim = Number(g.trim);
    document.getElementById('in-trim').value = curTrim;
    previewTrim(curTrim);
  }
  if(g.auto_home !== undefined && g.auto_home !== prevFs.auto_home){
    prevFs.auto_home = g.auto_home;
    document.getElementById('chk-auto-home').checked = !!g.auto_home;
  }
  if(g.gps_loss_hold !== undefined && g.gps_loss_hold !== prevFs.gps_loss_hold){
    prevFs.gps_loss_hold = g.gps_loss_hold;
    document.getElementById('chk-gps-hold').checked = !!g.gps_loss_hold;
  }
  if(g.mission_rth !== undefined && g.mission_rth !== prevFs.mission_rth){
    prevFs.mission_rth = g.mission_rth;
    missionRth = !!g.mission_rth;
    document.getElementById('chk-fs-mrth').checked = missionRth;
    document.getElementById('chk-mis-rth').checked = missionRth;
  }
  if(g.mission_loop !== undefined && g.mission_loop !== prevFs.mission_loop){
    prevFs.mission_loop = g.mission_loop;
    missionLoop = !!g.mission_loop;
    document.getElementById('chk-fs-loop').checked = missionLoop;
    document.getElementById('chk-mis-loop').checked = missionLoop;
  }

  const fsReason = (g.fs_reason && g.fs_reason !== 'none') ? g.fs_reason : (g.fence_breach ? 'geofence' : 'none');
  document.getElementById('fs-reason-lbl').innerText = fsReason.toUpperCase();
  const fsBan = document.getElementById('fs-banner');
  const showBan = (fsReason !== 'none') && (g.rth_active || g.fence_breach || fsReason !== fsBannerAckReason);
  if(showBan && fsReason !== 'none'){
    const mapMsg = {
      idle_timeout: 'AUTO-RTH ENGAGED: 5-MIN IDLE TIMEOUT',
      link_lost: 'FAILSAFE ENGAGED: LINK LOST RTH',
      geofence: 'FAILSAFE ALERT: GEOFENCE BREACH',
      low_vbat: 'FAILSAFE ENGAGED: LOW BATTERY RTH',
      gps_loss: 'FAILSAFE HOLD: GPS SIGNAL LOST'
    };
    document.getElementById('fs-b-txt').innerText = mapMsg[fsReason] || ('FAILSAFE: '+fsReason.toUpperCase());
    fsBan.className = 'fs-banner ' + (fsReason==='geofence'||fsReason==='low_vbat' ? 'crit' : (g.rth_active ? 'rth' : ''));
    fsBan.style.display = 'flex';
  } else {
    fsBan.style.display = 'none';
  }

  if(g.home_set && (g.home_lat || g.home_lon)){
    homePt = {lat:g.home_lat, lon:g.home_lon};
    document.getElementById('hud-home').innerText = (g.dist_home_m||0) + 'm';
  }

  if(g.cal){
    const c = g.cal;
    calSpinning = !!c.active;
    const b = document.getElementById('b-spin');
    b.innerText = calSpinning ? `Finish 360 (${c.samples})` : '1. Start 360 Spin';
    b.classList.toggle('ok', calSpinning);
    document.getElementById('cal-stat').innerText =
      `Hdg: ${hdg.toFixed(1)} deg | BowOff: ${c.bow_off} deg | Inv: ${c.invert} | Off:(${c.ox},${c.oy}) Smp:${c.samples}`;
  }

  const fixEl = document.getElementById('hud-fix');
  if(!g.fix || !g.lat || !g.lon){
    fixEl.innerText = `SRCH(${g.sats||0})`; fixEl.style.color = '#E6493C';
    if(vessel) vessel.heading = hdg;
    if(curLayer==='radar') renderRadar(); else updateLeaflet();
    return;
  }
  fixEl.innerText = `${g.sats}sat`; fixEl.style.color = '#B7D3A8';
  vessel = {lat:g.lat, lon:g.lon, speed:g.speed_kmph||0, heading:hdg, t:Date.now()};
  if(!startPt){ startPt = {lat:g.lat, lon:g.lon}; if(lMap) lMap.setView([g.lat,g.lon],18); }

  if(trail.length>0){
    const last = trail[trail.length-1];
    const d = havM(last.lat,last.lon,g.lat,g.lon);
    if(d>=0.5 || (Date.now()-last.t>4000)){
      totalDistM += d;
      trail.push({lat:g.lat, lon:g.lon, t:Date.now()});
      if(trail.length>1500) trail.shift();
    }
  } else trail.push({lat:g.lat, lon:g.lon, t:Date.now()});
  document.getElementById('hud-dist').innerText = totalDistM.toFixed(0)+'m';

  if(curLayer==='radar') renderRadar(); else updateLeaflet();
}

// ── Offline Phosphor Vector Radar ────────────────────────────────────
function getMapRef(){
  return vessel || homePt || startPt || phonePt || (missionWps.length ? missionWps[0] : null);
}
function resizeRadar(){
  const p = canvas.parentElement;
  if(!p) return;
  const r = p.getBoundingClientRect();
  if(r.width<10||r.height<10) return;
  const dpr = window.devicePixelRatio||1;
  canvas.width = r.width*dpr; canvas.height = r.height*dpr;
  ctx.setTransform(dpr,0,0,dpr,0,0); renderRadar();
}
window.addEventListener('resize', resizeRadar);
if(typeof ResizeObserver!=='undefined' && canvas.parentElement){
  new ResizeObserver(()=>{ if(curLayer==='radar') resizeRadar(); }).observe(canvas.parentElement);
}

function ll2px(la,lo,cla,clo,w,h){
  const cosLat = Math.max(0.01, Math.cos(cla*Math.PI/180));
  const dx = (lo-clo)*111320*cosLat;
  const dy = (la-cla)*111132;
  return {x:w/2 + dx*rZoom + panX, y:h/2 - dy*rZoom + panY};
}
function px2ll(px,py,cla,clo,w,h){
  const cosLat = Math.max(0.01, Math.cos(cla*Math.PI/180));
  const dx = (px - w/2 - panX) / rZoom;
  const dy = -(py - h/2 - panY) / rZoom;
  return {lat: Number((cla + dy/111132).toFixed(7)), lon: Number((clo + dx/(111320*cosLat)).toFixed(7))};
}

function renderRadar(){
  const dpr = window.devicePixelRatio||1, w=canvas.width/dpr, h=canvas.height/dpr;
  if(w<10||h<10) return;
  ctx.clearRect(0,0,w,h);
  const ref = getMapRef();
  const cla = ref ? ref.lat : 0, clo = ref ? ref.lon : 0;
  const cx=w/2+panX, cy=h/2+panY;

  // Phosphor sage dot crosshair & range rings
  ctx.strokeStyle='rgba(183,211,168,0.16)'; ctx.lineWidth=1;
  ctx.beginPath(); ctx.moveTo(cx,0); ctx.lineTo(cx,h); ctx.moveTo(0,cy); ctx.lineTo(w,cy); ctx.stroke();
  ctx.font='9px "IBM Plex Mono",monospace'; ctx.fillStyle='rgba(183,211,168,0.5)';
  [10,25,50,100,200,500].forEach(rm=>{
    const rp = rm*rZoom;
    if(rp>12 && rp<Math.max(w,h)*1.5){
      ctx.beginPath(); ctx.arc(cx,cy,rp,0,Math.PI*2); ctx.stroke();
      ctx.fillText(rm+'M', cx+rp+3, cy-2);
    }
  });
  ctx.fillStyle='#F2541B'; ctx.fillText('N', cx-3, 14);

  if(!ref){
    ctx.fillStyle='#6C7D63'; ctx.textAlign='center';
    ctx.fillText('AWAITING GPS FIX / HOME (+PHONE GPS)', w/2, h/2);
    ctx.textAlign='start'; return;
  }

  // Geofence circle
  if(lastTlm.fence_active && homePt){
    const fR = Math.max(10, parseFloat(document.getElementById('in-fence-r').value || '60')) * rZoom;
    const hp = ll2px(homePt.lat, homePt.lon, cla, clo, w, h);
    ctx.save(); ctx.setLineDash([5,4]); ctx.strokeStyle = lastTlm.fence_breach ? '#E6493C' : '#E08A0D';
    ctx.lineWidth=1.5; ctx.beginPath(); ctx.arc(hp.x, hp.y, fR, 0, Math.PI*2); ctx.stroke(); ctx.restore();
  }
  // Orbit target ring
  if((lastTlm.orbit_active || lastTlm.extra_mode==='orbit') && (orbitPt || homePt || vessel)){
    const oc = orbitPt || homePt || vessel;
    const op = ll2px(oc.lat, oc.lon, cla, clo, w, h);
    ctx.save(); ctx.setLineDash([4,4]); ctx.strokeStyle='#B7D3A8'; ctx.lineWidth=1.5;
    ctx.beginPath(); ctx.arc(op.x, op.y, orbitRadM*rZoom, 0, Math.PI*2); ctx.stroke(); ctx.restore();
  }

  // Boat Trail
  if(trail.length>1){
    ctx.save(); ctx.setLineDash([4,5]); ctx.beginPath(); ctx.strokeStyle='rgba(183,211,168,0.68)'; ctx.lineWidth=2.0;
    trail.forEach((p,i)=>{ const pt=ll2px(p.lat,p.lon,cla,clo,w,h); i?ctx.lineTo(pt.x,pt.y):ctx.moveTo(pt.x,pt.y); });
    ctx.stroke(); ctx.restore();
  }

  // Mission Route Path (Signal Orange)
  if(missionWps.length>0){
    const orig = vessel || homePt;
    if(orig){
      const op = ll2px(orig.lat, orig.lon, cla, clo, w, h);
      const w0 = ll2px(missionWps[0].lat, missionWps[0].lon, cla, clo, w, h);
      ctx.save(); ctx.setLineDash([4,4]); ctx.strokeStyle='rgba(242,84,27,0.6)'; ctx.lineWidth=1.5;
      ctx.beginPath(); ctx.moveTo(op.x,op.y); ctx.lineTo(w0.x,w0.y); ctx.stroke(); ctx.restore();
    }
    if(missionWps.length>1){
      ctx.save(); ctx.setLineDash([5,5]); ctx.beginPath(); ctx.strokeStyle='rgba(242,84,27,0.82)'; ctx.lineWidth=2.0;
      missionWps.forEach((wp,i)=>{ const pt=ll2px(wp.lat,wp.lon,cla,clo,w,h); i?ctx.lineTo(pt.x,pt.y):ctx.moveTo(pt.x,pt.y); });
      ctx.stroke(); ctx.restore();
      const last = ll2px(missionWps[missionWps.length-1].lat, missionWps[missionWps.length-1].lon, cla, clo, w, h);
      const retPt = (missionLoop && missionWps.length>1) ? missionWps[0] : (missionRth && homePt ? homePt : null);
      if(retPt){
        const rp = ll2px(retPt.lat, retPt.lon, cla, clo, w, h);
        ctx.save(); ctx.setLineDash([4,4]); ctx.strokeStyle = missionLoop ? '#F2541B' : '#B7D3A8';
        ctx.beginPath(); ctx.moveTo(last.x,last.y); ctx.lineTo(rp.x,rp.y); ctx.stroke(); ctx.restore();
      }
    }
    missionWps.forEach((wp,i)=>{
      const pt=ll2px(wp.lat,wp.lon,cla,clo,w,h);
      const isTarget = !!lastTlm.mission_active && i === (lastTlm.wp_idx||0);
      if(i===inspIdx || isTarget){
        ctx.strokeStyle = isTarget ? '#B7D3A8' : '#FFFBF7'; ctx.lineWidth=1.8;
        ctx.beginPath(); ctx.arc(pt.x, pt.y, 11, 0, Math.PI*2); ctx.stroke();
      }
      ctx.fillStyle = isTarget ? '#2E9B52' : '#F2541B';
      ctx.beginPath(); ctx.arc(pt.x,pt.y,6.5,0,Math.PI*2); ctx.fill();
      ctx.fillStyle='#FFFBF7'; ctx.font='bold 8px "IBM Plex Mono",monospace'; ctx.textAlign='center';
      ctx.fillText(String(i+1), pt.x, pt.y+3);
      ctx.textAlign='start'; ctx.fillStyle='#F2F0EA'; ctx.font='9px "IBM Plex Mono",monospace';
      ctx.fillText('W'+(i+1), pt.x+9, pt.y+3);
    });
  }

  if(homePt){
    const hp=ll2px(homePt.lat,homePt.lon,cla,clo,w,h);
    ctx.fillStyle='#D63A2E'; ctx.beginPath(); ctx.arc(hp.x,hp.y,6,0,Math.PI*2); ctx.fill();
    ctx.strokeStyle='#FFFBF7'; ctx.lineWidth=1.5; ctx.stroke();
    ctx.fillStyle='#FFFBF7'; ctx.font='bold 9px "IBM Plex Mono",monospace'; ctx.fillText('HOME',hp.x+8,hp.y+3);
  }
  if(vessel){
    const vp=ll2px(vessel.lat,vessel.lon,cla,clo,w,h);
    const rad=(vessel.heading||0)*Math.PI/180;
    ctx.save(); ctx.translate(vp.x,vp.y); ctx.rotate(rad);
    // Forward heading sightline
    ctx.strokeStyle='rgba(183,211,168,0.75)'; ctx.lineWidth=1.6; ctx.setLineDash([4,4]);
    ctx.beginPath(); ctx.moveTo(0,-14); ctx.lineTo(0,-54); ctx.stroke(); ctx.setLineDash([]);
    ctx.fillStyle='#B7D3A8';
    ctx.beginPath(); ctx.moveTo(0,-24); ctx.lineTo(4,-17); ctx.lineTo(-4,-17); ctx.closePath(); ctx.fill();
    // Machined hull silhouette
    ctx.fillStyle='#1B1E1A'; ctx.strokeStyle='#B7D3A8'; ctx.lineWidth=2;
    ctx.beginPath();
    ctx.moveTo(0,-15); ctx.lineTo(8,-4); ctx.lineTo(7,12); ctx.lineTo(-7,12); ctx.lineTo(-8,-4);
    ctx.closePath(); ctx.fill(); ctx.stroke();
    // Signal Orange bow nose
    ctx.fillStyle='#F2541B';
    ctx.beginPath(); ctx.moveTo(0,-15); ctx.lineTo(4,-7); ctx.lineTo(-4,-7); ctx.closePath(); ctx.fill();
    // Port / Starboard lamps
    ctx.fillStyle='#D63A2E'; ctx.fillRect(-6,9,4,3);
    ctx.fillStyle='#2E9B52'; ctx.fillRect(2,9,4,3);
    ctx.restore();
  }
}

// Radar Touch Pan, Pinch-Zoom & Tap-to-Place/Inspect
const rPtrs = new Map();
let rMoved = 0, rDownMs = 0, rLastPanX = 0, rLastPanY = 0, rLastPinchD = 0;
canvas.addEventListener('pointerdown',(e)=>{
  canvas.setPointerCapture?.(e.pointerId);
  rPtrs.set(e.pointerId, {x:e.clientX, y:e.clientY, sx:e.clientX, sy:e.clientY});
  if(rPtrs.size===1){
    rMoved = 0; rDownMs = Date.now();
    rLastPanX = e.clientX - panX; rLastPanY = e.clientY - panY;
  } else if(rPtrs.size===2){
    const pts = [...rPtrs.values()];
    rLastPinchD = Math.hypot(pts[1].x-pts[0].x, pts[1].y-pts[0].y);
    rMoved = 999;
  }
});
canvas.addEventListener('pointermove',(e)=>{
  if(!rPtrs.has(e.pointerId)) return;
  const p = rPtrs.get(e.pointerId);
  p.x = e.clientX; p.y = e.clientY;
  if(rPtrs.size===1){
    const d = Math.hypot(e.clientX - p.sx, e.clientY - p.sy);
    if(d > rMoved) rMoved = d;
    if(rMoved >= 6){
      panX = e.clientX - rLastPanX; panY = e.clientY - rLastPanY;
      renderRadar();
    }
  } else if(rPtrs.size===2){
    const pts = [...rPtrs.values()];
    const nd = Math.hypot(pts[1].x-pts[0].x, pts[1].y-pts[0].y);
    if(rLastPinchD > 10 && nd > 10){
      rZoom = Math.max(0.25, Math.min(24, rZoom * (nd / rLastPinchD)));
      renderRadar();
    }
    rLastPinchD = nd;
  }
});
function endRadarPtr(e){
  const p = rPtrs.get(e.pointerId);
  const wasSingle = rPtrs.size === 1;
  rPtrs.delete(e.pointerId);
  if(wasSingle && p && rMoved < 7 && (Date.now()-rDownMs) < 450 && e.type==='pointerup'){
    const rect = canvas.getBoundingClientRect();
    const x = e.clientX - rect.left, y = e.clientY - rect.top;
    const dpr = window.devicePixelRatio||1, w=canvas.width/dpr, h=canvas.height/dpr;
    const ref = getMapRef();
    if(ref){
      let hit = -1, best = 20;
      missionWps.forEach((wp,i)=>{
        const pt = ll2px(wp.lat, wp.lon, ref.lat, ref.lon, w, h);
        const dist = Math.hypot(pt.x - x, pt.y - y);
        if(dist < best){ best = dist; hit = i; }
      });
      if(hit >= 0){ showWpInspect(hit); vib(15); return; }
    }
    if(wpTapMode){
      if(!ref){ toast('Need Boat GPS, Home, or Phone GPS first'); return; }
      const ll = px2ll(x, y, ref.lat, ref.lon, w, h);
      if(addWpPoint(ll.lat, ll.lon)) toast(`Placed W${missionWps.length} on Radar`);
    } else if(inspIdx >= 0){
      closeWpInspect();
    }
  }
}
canvas.addEventListener('pointerup', endRadarPtr);
canvas.addEventListener('pointercancel', (e)=>rPtrs.delete(e.pointerId));
canvas.addEventListener('wheel', (e)=>{ e.preventDefault(); zoomMap(e.deltaY<0?1.18:0.85); }, {passive:false});

function zoomMap(f){
  vib(15);
  if(curLayer==='radar'){ rZoom=Math.max(.25,Math.min(24,rZoom*f)); renderRadar(); }
  else if(lMap){ f>1 ? lMap.zoomIn() : lMap.zoomOut(); }
}
function centerBoat(){
  vib(15);
  if(curLayer==='radar'){ panX=panY=0; renderRadar(); }
  else if(lMap){
    const pt = vessel || homePt || phonePt;
    if(pt) lMap.setView([pt.lat,pt.lon], 18);
  }
}
function clearTrail(){
  if(Date.now() - clearArmMs > 3000){
    clearArmMs = Date.now();
    toast('Tap CLR TRAIL again to confirm');
    return;
  }
  clearArmMs = 0;
  trail=[]; totalDistM=0; document.getElementById('hud-dist').innerText='0m';
  renderRadar(); if(lLine) lLine.setLatLngs([]);
  toast('Trail Cleared');
}

function switchToRadar(msg){
  curLayer='radar';
  const fb=document.getElementById('fab-layer');
  const mEl=document.getElementById('leaflet-map');
  const rEl=document.getElementById('radar-canvas');
  const subLbl=document.getElementById('vp-sub-lbl');
  if(fb) fb.innerText='R';
  if(subLbl && curView==='map') subLbl.innerText='RADAR';
  if(mEl) mEl.style.display='none';
  if(rEl) rEl.style.display='block';
  resizeRadar();
  if(msg) toast(msg);
}

function retryLoadLeaflet(cb){
  if(typeof L!=='undefined'){ if(cb) cb(); return; }
  if(leafletLoading) return;
  leafletLoading = true;
  let done = false;
  const finish = (ok)=>{
    if(done) return;
    done = true;
    leafletLoading = false;
    if(ok && typeof L!=='undefined'){ if(cb) cb(); }
    else switchToRadar('No internet \u2014 Vector Radar active');
  };
  const css = document.createElement('link');
  css.rel = 'stylesheet';
  css.href = 'https://cdn.jsdelivr.net/npm/leaflet@1.9.4/dist/leaflet.css';
  document.head.appendChild(css);
  const loadJs = (url, fallbackUrl)=>{
    const s = document.createElement('script');
    s.async = true;
    s.src = url;
    s.onload = ()=>finish(true);
    s.onerror = ()=>{ if(fallbackUrl) loadJs(fallbackUrl, null); else finish(false); };
    document.head.appendChild(s);
  };
  loadJs('https://cdn.jsdelivr.net/npm/leaflet@1.9.4/dist/leaflet.js', 'https://unpkg.com/leaflet@1.9.4/dist/leaflet.js');
  setTimeout(()=>{ if(!done && typeof L==='undefined') finish(false); }, 5000);
}

function toggleLayer(){
  vib(15);
  const rEl=document.getElementById('radar-canvas'), mEl=document.getElementById('leaflet-map'), fb=document.getElementById('fab-layer');
  if(typeof L==='undefined'){
    toast('Loading Google Maps...');
    retryLoadLeaflet(()=>{ userManuallyChoseMap=true; userChoseRadar=false; toggleLayer(); });
    return;
  }
  if(!lMap) initLeaflet();
  const setLyr = (name, lbl, addLyr) => {
    userManuallyChoseMap=true; userChoseRadar=false; curLayer=name; fb.innerText=lbl;
    const subLbl=document.getElementById('vp-sub-lbl');
    if(subLbl && curView==='map') subLbl.innerText = name.toUpperCase();
    tileErrCount=0; tileLoadedOk=false;
    rEl.style.display='none'; mEl.style.display='block';
    if(lMap){
      [gHyb,gSat,gMap,osmLyr].forEach(ly=>{ if(ly && lMap.hasLayer(ly)) lMap.removeLayer(ly); });
      if(addLyr) lMap.addLayer(addLyr);
      lMap.invalidateSize();
      updateLeaflet();
    }
  };
  if(curLayer==='radar') setLyr('ghyb','G',gHyb);
  else if(curLayer==='ghyb') setLyr('gsat','S',gSat);
  else if(curLayer==='gsat') setLyr('gmap','M',gMap);
  else if(curLayer==='gmap') setLyr('osm','O',osmLyr);
  else { userChoseRadar=true; userManuallyChoseMap=false; switchToRadar(); }
}

function onLeafletReady(){
  if(typeof L==='undefined' || userChoseRadar || lMap) return;
  curLayer='ghyb';
  tileErrCount=0; tileLoadedOk=false;
  document.getElementById('fab-layer').innerText='G';
  const subLbl=document.getElementById('vp-sub-lbl');
  if(subLbl && curView==='map') subLbl.innerText='GHYB';
  document.getElementById('radar-canvas').style.display='none';
  document.getElementById('leaflet-map').style.display='block';
  initLeaflet();
  if(lMap){
    lMap.invalidateSize();
    if(vessel) lMap.setView([vessel.lat, vessel.lon], 18);
    else if(homePt) lMap.setView([homePt.lat, homePt.lon], 18);
    updateLeaflet();
  }
}

function initLeaflet(){
  if(typeof L==='undefined'){
    switchToRadar(); return;
  }
  if(!lMap){
    gHyb   = L.tileLayer('https://mt1.google.com/vt/lyrs=y&x={x}&y={y}&z={z}',{maxZoom:21});
    gSat   = L.tileLayer('https://mt1.google.com/vt/lyrs=s&x={x}&y={y}&z={z}',{maxZoom:21});
    gMap   = L.tileLayer('https://mt1.google.com/vt/lyrs=m&x={x}&y={y}&z={z}',{maxZoom:21});
    osmLyr = L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png',{maxZoom:19});
    const onTileOk  = ()=>{ tileLoadedOk = true; tileErrCount = 0; };
    const onTileErr = ()=>{
      tileErrCount++;
      if(!tileLoadedOk && curLayer!=='radar' && (!userManuallyChoseMap || tileErrCount >= 6)){
        switchToRadar();
      }
    };
    [gHyb,gSat,gMap,osmLyr].forEach(ly=>{ ly.on('tileload', onTileOk); ly.on('tileerror', onTileErr); });
    lMap = L.map('leaflet-map',{center:[25.297,83.106],zoom:16,maxZoom:21,zoomControl:false,attributionControl:false,layers:[gHyb]});
    lLine    = L.polyline([],{color:'#B7D3A8',weight:2.5,dashArray:'4,5',opacity:.8}).addTo(lMap);
    lRoute   = L.polyline([],{color:'#F2541B',weight:2.5,dashArray:'6,6',opacity:.85}).addTo(lMap);
    lRetLine = L.polyline([],{color:'#2E9B52',weight:2,dashArray:'5,5',opacity:.85}).addTo(lMap);
    lHdgRay  = L.polyline([],{color:'#B7D3A8',weight:2.2,dashArray:'5,5',opacity:.9}).addTo(lMap);
    lWps     = L.layerGroup().addTo(lMap);
    lMap.on('click',(e)=>{
      if(!wpTapMode){ if(inspIdx>=0) closeWpInspect(); return; }
      if(addWpPoint(e.latlng.lat, e.latlng.lng)) toast(`Placed W${missionWps.length}`);
    });
  }
}

function updateLeaflet(){
  if(!lMap) return;
  if(trail.length>0) lLine.setLatLngs(trail.map(p=>[p.lat,p.lon]));
  if(lRoute) lRoute.setLatLngs(missionWps.map(w=>[w.lat,w.lon]));
  if(lRetLine){
    if(missionWps.length>1 && missionLoop){
      lRetLine.setLatLngs([[missionWps[missionWps.length-1].lat,missionWps[missionWps.length-1].lon],[missionWps[0].lat,missionWps[0].lon]]);
    } else if(missionWps.length>0 && missionRth && homePt){
      lRetLine.setLatLngs([[missionWps[missionWps.length-1].lat,missionWps[missionWps.length-1].lon],[homePt.lat,homePt.lon]]);
    } else lRetLine.setLatLngs([]);
  }
  if(lWps){
    lWps.clearLayers();
    missionWps.forEach((wp,i)=>{
      const isTgt = !!lastTlm.mission_active && i === (lastTlm.wp_idx||0);
      const bg = i===inspIdx ? '#181816' : (isTgt ? '#2E9B52' : '#F2541B');
      const ic = L.divIcon({className:'',html:`<div style="background:${bg};color:#FFFBF7;border:2px solid #FFFBF7;border-radius:50%;width:22px;height:22px;font-size:10px;font-weight:700;font-family:monospace;display:flex;align-items:center;justify-content:center;box-shadow:0 2px 6px rgba(0,0,0,.5);">${i+1}</div>`,iconSize:[22,22],iconAnchor:[11,11]});
      const mk = L.marker([wp.lat,wp.lon],{icon:ic,draggable:true}).addTo(lWps);
      mk.on('click', (ev)=>{ L.DomEvent.stopPropagation(ev); showWpInspect(i); });
      mk.on('dragend', (ev)=>{ const p = ev.target.getLatLng(); missionWps[i] = {lat:Number(p.lat.toFixed(7)), lon:Number(p.lng.toFixed(7))}; updateWpUi(); });
    });
  }
  if(lastTlm.fence_active && homePt){
    const fR = Math.max(10, parseFloat(document.getElementById('in-fence-r').value || '60'));
    const col = lastTlm.fence_breach ? '#D63A2E' : '#E08A0D';
    if(!lFence) lFence = L.circle([homePt.lat,homePt.lon],{radius:fR,color:col,weight:1.5,dashArray:'5,5',fillOpacity:.05}).addTo(lMap);
    else { lFence.setLatLng([homePt.lat,homePt.lon]); lFence.setRadius(fR); lFence.setStyle({color:col}); }
  } else if(lFence){ lMap.removeLayer(lFence); lFence = null; }
  if((lastTlm.orbit_active || lastTlm.extra_mode==='orbit') && (orbitPt || homePt || vessel)){
    const oc = orbitPt || homePt || vessel;
    if(!lOrbit) lOrbit = L.circle([oc.lat,oc.lon],{radius:orbitRadM,color:'#B7D3A8',weight:1.5,dashArray:'4,4',fillOpacity:.05}).addTo(lMap);
    else { lOrbit.setLatLng([oc.lat,oc.lon]); lOrbit.setRadius(orbitRadM); }
  } else if(lOrbit){ lMap.removeLayer(lOrbit); lOrbit = null; }

  if(vessel){
    const h = vessel.heading||0;
    const hRad = h * Math.PI / 180;
    const dLat = (25.0 * Math.cos(hRad)) / 111132.0;
    const dLon = (25.0 * Math.sin(hRad)) / (111320.0 * Math.max(0.01, Math.cos(vessel.lat * Math.PI / 180)));
    if(lHdgRay) lHdgRay.setLatLngs([[vessel.lat, vessel.lon], [vessel.lat + dLat, vessel.lon + dLon]]);
    const boatSvg = `<svg width="38" height="38" viewBox="0 0 38 38" style="transform:rotate(${h}deg);filter:drop-shadow(0 2px 4px rgba(0,0,0,.55));"><line x1="19" y1="10" x2="19" y2="2" stroke="#B7D3A8" stroke-width="2.2" stroke-linecap="round"/><polygon points="15,7 19,1 23,7" fill="#FFFBF7"/><path d="M19 8 L27 19 L25 32 L13 32 L11 19 Z" fill="#1B1E1A" stroke="#B7D3A8" stroke-width="2" stroke-linejoin="round"/><polygon points="19,8 23,16 15,16" fill="#F2541B"/><rect x="13" y="29" width="4" height="3" rx="1" fill="#D63A2E"/><rect x="21" y="29" width="4" height="3" rx="1" fill="#2E9B52"/></svg>`;
    const icon = L.divIcon({className:'',html:boatSvg,iconSize:[38,38],iconAnchor:[19,19]});
    if(!lBoat) lBoat = L.marker([vessel.lat,vessel.lon],{icon}).addTo(lMap);
    else { lBoat.setLatLng([vessel.lat,vessel.lon]); lBoat.setIcon(icon); }
  }
  if(homePt){
    if(!lHome){
      const hi = L.divIcon({className:'',html:`<div style="background:#D63A2E;color:#FFFBF7;border-radius:50%;width:18px;height:18px;border:2px solid #FFFBF7;font-size:10px;font-weight:700;font-family:monospace;display:flex;align-items:center;justify-content:center;">H</div>`,iconSize:[18,18],iconAnchor:[9,9]});
      lHome = L.marker([homePt.lat,homePt.lon],{icon:hi}).addTo(lMap);
    } else lHome.setLatLng([homePt.lat,homePt.lon]);
  }
}

// Fallback HTTP poll if WebSocket isn't active yet
setInterval(()=>{
  if(wsOk) return;
  fetch('/api/gps').then(r=>r.json()).then(handleTelemetry).catch(()=>{});
}, 1000);

window.addEventListener('DOMContentLoaded',()=>{
  switchToRadar();
  startMatrixLoop();
  if(typeof requestAnimationFrame==='function') requestAnimationFrame(resizeRadar);
  setTimeout(resizeRadar, 120);
  refreshPresetSelect(); connectWs(); renderIdleHud();
  fetch('/api/gps').then(r=>r.json()).then(handleTelemetry).catch(()=>{});
});
</script>
</body>
</html>
)SWAMN_HTML";
