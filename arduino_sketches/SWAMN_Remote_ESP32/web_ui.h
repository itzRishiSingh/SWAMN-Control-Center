#pragma once
/*
  web_ui.h — Responsive Phone-First & Desktop Offline Ground Station (PROGMEM)
  =============================================================================
  Served directly from Flash on http://192.168.4.1/ (zero external assets required).
  Supports real-time WebSocket (ws://192.168.4.1:81) with automatic HTTP fallback,
  100% offline Vector Radar WP planning, 5-min Idle Auto-RTH telemetry & failsafe
  shield, and mobile multi-guard touch-release protection.
*/

#include <Arduino.h>

static const char SWAMN_INDEX_HTML[] PROGMEM = R"SWAMN_HTML(<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1.0,maximum-scale=1.0,user-scalable=no,viewport-fit=cover">
<meta name="mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-capable" content="yes">
<meta name="theme-color" content="#030A16">
<title>SWAMN Ground Station</title>
<link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css" media="print" onload="this.media='all'" onerror="this.onerror=null;this.href='https://cdn.jsdelivr.net/npm/leaflet@1.9.4/dist/leaflet.css';">
<script async src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js" onload="window.onLeafletReady&&onLeafletReady()" onerror="this.onerror=null;var s=document.createElement('script');s.async=true;s.src='https://cdn.jsdelivr.net/npm/leaflet@1.9.4/dist/leaflet.js';s.onload=function(){window.onLeafletReady&&onLeafletReady();};s.onerror=function(){window.LEAFLET_FAILED=true;};document.head.appendChild(s);"></script>
<style>
:root{
  --bg:#030A16;--bg2:#061224;--card:rgba(9,23,46,.90);--card-s:#0A182E;
  --border:#153663;--border-hi:#1F5496;--cobalt:#003B8E;--azure:#007AD9;
  --cyan:#14C8F7;--aqua:#2CE0FF;--ok:#10D9A0;--warn:#F59E0B;--bad:#EF4444;
  --txt:#F0F8FF;--dim:#85A8D0;
}
*{box-sizing:border-box;margin:0;padding:0;-webkit-tap-highlight-color:transparent;-webkit-touch-callout:none;user-select:none;-webkit-user-select:none;}
input,select,textarea{user-select:text;-webkit-user-select:text;}
html,body{background:radial-gradient(circle at 50% 0%,#081B38 0%,var(--bg) 70%);color:var(--txt);font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif;width:100%;height:100%;height:100dvh;overflow:hidden;touch-action:manipulation;display:flex;flex-direction:column;}
header{background:rgba(5,14,30,.96);border-bottom:1px solid var(--border);padding:4px 8px;display:flex;align-items:center;justify-content:space-between;gap:6px;flex-shrink:0;box-shadow:0 2px 16px rgba(0,0,0,.45);}
.brand{display:flex;align-items:center;gap:6px;min-width:0;}
.logo-mark{width:26px;height:26px;flex-shrink:0;filter:drop-shadow(0 0 6px rgba(20,200,247,.35));}
.logo-word{height:15px;width:auto;flex-shrink:0;}
.badge{font-size:9px;padding:2px 6px;border-radius:4px;background:rgba(20,200,247,.14);color:var(--aqua);font-weight:800;border:1px solid rgba(20,200,247,.35);letter-spacing:.5px;}
.btn-xs{background:rgba(10,24,46,.95);border:1px solid var(--border-hi);color:#CBE5FF;font-size:10px;font-weight:700;padding:4px 7px;border-radius:5px;cursor:pointer;}
.btn-xs.act{border-color:var(--cyan);color:var(--aqua);}
.sw-grp{display:flex;background:#040D1C;border:1px solid var(--border);border-radius:7px;padding:2px;gap:2px;}
.sw{background:transparent;border:none;color:var(--dim);font-size:10px;font-weight:800;padding:4px 8px;border-radius:5px;cursor:pointer;white-space:nowrap;}
.sw.active{background:linear-gradient(135deg,var(--cobalt),var(--azure));color:#fff;box-shadow:0 0 10px rgba(0,122,217,.45);}
.pills{display:flex;gap:4px;align-items:center;flex-wrap:wrap;}
.pill{font-size:9px;font-weight:800;padding:2px 6px;border-radius:10px;background:#0C1D38;color:#6C8CB3;border:1px solid #1A3A68;white-space:nowrap;font-family:monospace;}
.pill.on{background:rgba(16,217,160,.15);color:#34E8B6;border-color:rgba(16,217,160,.45);}
.pill.info{background:rgba(20,200,247,.14);color:var(--aqua);border-color:rgba(20,200,247,.42);}
.pill.warn{background:rgba(245,158,11,.18);color:#FBBF24;border-color:rgba(245,158,11,.55);}
.pill.bad{background:rgba(239,68,68,.18);color:#FCA5A5;border-color:rgba(239,68,68,.55);}
.pill.pulse{background:rgba(44,224,255,.22);color:#fff;border-color:var(--aqua);animation:swPulse 1.1s infinite;}
@keyframes swPulse{0%,100%{box-shadow:0 0 0 0 rgba(44,224,255,.55);}50%{box-shadow:0 0 0 6px rgba(44,224,255,0);}}

.gs-body{flex:1;min-height:0;width:100%;}
.panel-card{background:var(--card);border:1px solid var(--border);border-radius:9px;padding:7px;display:flex;flex-direction:column;justify-content:space-between;gap:5px;overflow:hidden;box-shadow:inset 0 1px 0 rgba(44,224,255,.06);}
.sub-sw{display:grid;grid-template-columns:1fr 1fr;gap:4px;}
.sub-b{background:#061224;border:1px solid var(--border);color:var(--dim);font-size:9px;font-weight:800;padding:5px;border-radius:5px;cursor:pointer;}
.sub-b.active{background:linear-gradient(135deg,var(--cobalt),var(--azure));color:#fff;border-color:var(--cyan);}
.joy-wrap{flex:1;display:flex;align-items:center;justify-content:center;min-height:110px;}
.joy-base{width:126px;height:126px;border-radius:50%;background:radial-gradient(circle,#0F264A 0%,#061224 72%,#040B16 100%);border:2px solid var(--border-hi);position:relative;touch-action:none;box-shadow:inset 0 0 22px rgba(20,200,247,.12),0 0 14px rgba(0,59,142,.25);}
.joy-base::before{content:'';position:absolute;inset:18px;border-radius:50%;border:1px dashed rgba(20,200,247,.22);pointer-events:none;}
.joy-knob{width:46px;height:46px;border-radius:50%;background:radial-gradient(circle at 35% 30%,var(--aqua) 0%,var(--azure) 65%,var(--cobalt) 100%);border:2px solid #BAE6FD;position:absolute;left:50%;top:50%;transform:translate(-50%,-50%);box-shadow:0 0 16px rgba(44,224,255,.65);pointer-events:none;}
.dpad-wrap{flex:1;display:none;flex-direction:column;align-items:center;justify-content:center;gap:4px;}
.dpad-row{display:flex;gap:4px;}
.btn-dp{width:48px;height:40px;border-radius:6px;background:#0C2040;border:1px solid var(--border-hi);color:var(--txt);font-size:12px;font-weight:800;display:flex;flex-direction:column;align-items:center;justify-content:center;cursor:pointer;touch-action:none;}
.btn-dp span{font-size:8px;color:var(--dim);}
.btn-dp.pressed,.btn-dp:active{background:var(--azure);border-color:var(--aqua);}
.meters{display:grid;grid-template-columns:1fr 1fr;gap:4px;}
.mbox{background:#040D1C;border:1px solid var(--border);border-radius:5px;padding:3px 6px;display:flex;justify-content:space-between;font-size:10px;color:var(--dim);}
.mval{color:var(--aqua);font-weight:800;font-family:monospace;}

.vp-panel{position:relative;background:#030A16;border:1px solid var(--border);border-radius:9px;overflow:hidden;min-height:180px;display:flex;flex-direction:column;}
.vp-stage{position:relative;flex:1;min-height:180px;}
.vp-box{position:absolute;top:0;right:0;bottom:0;left:0;width:100%;height:100%;}
#radar-canvas,#leaflet-map{width:100%;height:100%;}
#radar-canvas{display:block;background:radial-gradient(circle,#091D3A 0%,#030A16 88%);touch-action:none;}
#leaflet-map{display:none;background:#030A16;}
.hud-ov{position:absolute;top:6px;left:6px;display:flex;flex-wrap:wrap;gap:4px;z-index:500;pointer-events:none;max-width:calc(100% - 52px);}
.htag{background:rgba(4,12,26,.86);border:1px solid rgba(20,200,247,.30);border-radius:5px;padding:3px 6px;display:flex;flex-direction:column;min-width:50px;backdrop-filter:blur(4px);}
.hlbl{font-size:7px;font-weight:800;color:var(--dim);letter-spacing:.5px;}
.hval{font-size:11px;font-weight:800;color:var(--txt);font-family:monospace;}
.fabs{position:absolute;top:6px;right:6px;display:flex;flex-direction:column;gap:4px;z-index:500;}
.fab{width:34px;height:34px;border-radius:7px;background:rgba(9,23,46,.92);border:1px solid var(--border-hi);color:#fff;font-size:13px;font-weight:800;cursor:pointer;display:flex;align-items:center;justify-content:center;box-shadow:0 2px 8px rgba(0,0,0,.4);}
.fab.on{border-color:var(--aqua);background:linear-gradient(135deg,rgba(0,122,217,.65),rgba(20,200,247,.35));box-shadow:0 0 10px rgba(44,224,255,.4);}

.fs-banner{flex-shrink:0;background:linear-gradient(90deg,rgba(245,158,11,.94),rgba(180,83,9,.94));color:#fff;border-bottom:1px solid #FDE68A;padding:5px 8px;display:none;align-items:center;justify-content:space-between;gap:6px;font-size:10px;font-weight:800;}
.fs-banner.rth{background:linear-gradient(90deg,rgba(0,91,187,.95),rgba(20,168,240,.92));border-color:var(--aqua);}
.fs-banner.crit{background:linear-gradient(90deg,rgba(220,38,38,.95),rgba(153,27,27,.95));border-color:#FCA5A5;}

.wp-quick{position:absolute;left:6px;right:6px;bottom:6px;z-index:520;background:rgba(6,17,36,.92);border:1px solid var(--cyan);border-radius:7px;padding:5px 7px;display:none;align-items:center;justify-content:space-between;gap:5px;flex-wrap:wrap;backdrop-filter:blur(6px);}
.wp-inspect{position:absolute;left:6px;bottom:48px;z-index:530;background:rgba(9,23,46,.95);border:1px solid var(--aqua);border-radius:7px;padding:6px 8px;display:none;flex-direction:column;gap:4px;min-width:210px;max-width:calc(100% - 12px);box-shadow:0 6px 20px rgba(0,0,0,.6);}
.toast{position:absolute;left:50%;bottom:54px;transform:translateX(-50%);z-index:700;background:rgba(9,23,46,.95);border:1px solid var(--aqua);color:var(--txt);font-size:11px;font-weight:700;padding:6px 12px;border-radius:16px;display:none;white-space:nowrap;box-shadow:0 4px 14px rgba(0,0,0,.6);pointer-events:none;}

.btn-em{background:linear-gradient(135deg,#DC2626,#991B1B);border:2px solid #FCA5A5;color:#fff;font-size:12px;font-weight:900;padding:10px 6px;border-radius:8px;cursor:pointer;letter-spacing:1px;box-shadow:0 0 14px rgba(239,68,68,.35);}
.btn-em:active{transform:scale(.96);}
.sbar{display:flex;flex-direction:column;gap:3px;}
.stitle{font-size:8px;font-weight:800;color:var(--dim);display:flex;justify-content:space-between;}
.sbtns{display:grid;grid-template-columns:repeat(4,1fr);gap:3px;}
.spdb{padding:5px 0;font-size:9px;font-weight:800;background:#0C1E3B;border:1px solid var(--border-hi);color:var(--dim);border-radius:4px;cursor:pointer;}
.spdb.active{background:linear-gradient(135deg,var(--cobalt),var(--azure));color:#fff;border-color:var(--cyan);}
.qgrid{display:grid;grid-template-columns:1fr 1fr;gap:4px;}
.qb{padding:6px 2px;font-size:9.5px;font-weight:800;border-radius:5px;border:1px solid var(--border-hi);background:#0C1E3B;color:var(--txt);cursor:pointer;text-align:center;}
.qb.rth{border-color:var(--cyan);color:var(--aqua);background:rgba(20,200,247,.12);}
.qb.on{border-color:var(--ok);color:#34E8B6;background:rgba(16,217,160,.16);}
.qb.warn{border-color:var(--warn);color:#FBBF24;background:rgba(245,158,11,.15);}

#mission-viewport,#nav-viewport{overflow-y:auto;padding:8px;background:#040C1A;display:none;-webkit-overflow-scrolling:touch;}
.nav-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(250px,1fr));gap:8px;}
.ncard{background:var(--card);border:1px solid var(--border);border-radius:8px;padding:9px;display:flex;flex-direction:column;gap:6px;}
.ncard h4{font-size:11px;color:var(--aqua);letter-spacing:.7px;text-transform:uppercase;display:flex;justify-content:space-between;align-items:center;}
.nrow{display:flex;gap:5px;align-items:center;flex-wrap:wrap;}
.nb{padding:5px 8px;font-size:10px;font-weight:700;border-radius:5px;border:1px solid var(--border-hi);background:#0D203F;color:var(--txt);cursor:pointer;}
.nb.p{background:linear-gradient(135deg,var(--cobalt),var(--azure));border-color:var(--cyan);color:#fff;}
.nb.ok{background:rgba(16,217,160,.18);border-color:var(--ok);color:#34E8B6;}
.nb.w{background:rgba(245,158,11,.18);border-color:var(--warn);color:#FBBF24;}
.nb.d{background:rgba(239,68,68,.18);border-color:var(--bad);color:#FCA5A5;}
.nb.act{border-color:var(--aqua);background:rgba(20,200,247,.25);color:#fff;}
.nin{background:#040D1C;border:1px solid var(--border-hi);color:var(--txt);padding:4px 6px;border-radius:4px;font-size:11px;width:72px;}
.nin-w{width:110px;}
.nsel{background:#040D1C;border:1px solid var(--border-hi);color:var(--txt);padding:4px 6px;border-radius:4px;font-size:10.5px;}
.nstat{font-size:10px;color:var(--dim);font-family:monospace;line-height:1.4;}
.tog{display:inline-flex;align-items:center;gap:4px;font-size:10px;font-weight:700;color:#CBE5FF;background:#071429;border:1px solid var(--border);padding:4px 7px;border-radius:5px;cursor:pointer;}
.tog input{accent-color:var(--cyan);}
.wp-list{display:flex;flex-direction:column;gap:4px;max-height:185px;overflow-y:auto;padding-right:2px;}
.wp-row{display:flex;align-items:center;justify-content:space-between;gap:4px;background:#061224;border:1px solid var(--border);border-radius:5px;padding:4px 6px;font-size:10px;font-family:monospace;}
.wp-row.sel{border-color:var(--aqua);background:#0A2040;}
.wp-tag{background:var(--azure);color:#fff;font-weight:900;padding:1px 5px;border-radius:4px;font-size:9.5px;}
.fs-meter{height:6px;background:#040D1C;border:1px solid var(--border);border-radius:4px;overflow:hidden;}
.fs-fill{height:100%;background:linear-gradient(90deg,var(--azure),var(--aqua));width:100%;transition:width .4s;}
.fs-fill.warn{background:linear-gradient(90deg,#D97706,#FBBF24);}
.fs-fill.bad{background:linear-gradient(90deg,#DC2626,#EF4444);}
input[type=range]{accent-color:var(--aqua);}

@media(orientation:landscape){
  header{height:42px;}
  .gs-body{display:grid;grid-template-columns:186px 1fr 176px;grid-template-rows:100%;padding:5px;gap:6px;}
  .panel-card,.vp-panel{height:100%;}
}
@media(orientation:portrait){
  header{flex-wrap:wrap;padding:4px 7px;gap:4px;}
  .sw-grp{order:3;flex:1 1 100%;justify-content:center;}
  .pills{order:2;margin-left:auto;}
  .gs-body{display:grid;grid-template-columns:1fr 142px;grid-template-rows:minmax(220px,1fr) auto;padding:5px;gap:5px;overflow-y:auto;}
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
    <svg class="logo-mark" viewBox="0 0 100 100" aria-hidden="true">
      <defs>
        <linearGradient id="sg1" x1="0%" y1="0%" x2="100%" y2="100%">
          <stop offset="0%" stop-color="#003B8E"/><stop offset="65%" stop-color="#007AD9"/><stop offset="100%" stop-color="#14C8F7"/>
        </linearGradient>
        <linearGradient id="sg2" x1="0%" y1="100%" x2="100%" y2="0%">
          <stop offset="0%" stop-color="#007AD9"/><stop offset="55%" stop-color="#14C8F7"/><stop offset="100%" stop-color="#2CE0FF"/>
        </linearGradient>
      </defs>
      <path d="M27,19 C46,7 74,14 78,37 C79,43 75,49 70,53 C72,41 64,28 50,23 C42,20 34,19 27,19 Z" fill="url(#sg1)"/>
      <path d="M14,50 C13,31 27,19 46,23 C54,25 60,29 63,34 C51,29 38,31 28,37 C21,41 16,46 14,50 Z" fill="url(#sg1)"/>
      <path d="M32,78 C17,67 14,47 24,35 C31,27 41,27 50,31 C39,33 31,40 28,50 C25,60 27,70 32,78 Z" fill="url(#sg2)"/>
      <path d="M38,42 C31,55 34,71 47,78 C55,83 64,82 71,76 C58,89 35,88 26,70 C21,59 27,48 38,42 Z" fill="url(#sg1)"/>
      <path d="M41,51 C47,66 62,76 77,69 C82,67 85,62 87,56 C83,71 68,80 51,76 C41,73 37,61 41,51 Z" fill="url(#sg2)"/>
      <path d="M53,58 C64,58 74,52 79,43 C82,48 80,56 72,60 C65,63 58,61 53,58 Z" fill="url(#sg1)"/>
      <ellipse cx="73" cy="14" rx="3.4" ry="1.9" fill="#007AD9"/>
      <ellipse cx="81" cy="20" rx="3.8" ry="2.1" transform="rotate(15 81 20)" fill="#14C8F7"/>
      <path d="M86,28 C89,28 91,33 88.5,37 C86,35 85,32 86,28 Z" fill="#14C8F7"/>
      <path d="M79,31 C83,32 85,38 82,44 C79,40 78,35 79,31 Z" fill="#14C8F7"/>
      <path d="M70,48 C75,45 78,39 78,33 C75,38 71,43 70,48 Z" fill="#007AD9"/>
      <path d="M85,39 C89,40 90,46 86,51 C84,48 84,43 85,39 Z" fill="#2CE0FF"/>
      <path d="M89,50 C92,51 92,57 88,60 C87,57 87,53 89,50 Z" fill="#14C8F7"/>
    </svg>
    <svg class="logo-word" viewBox="0 0 118 22" aria-label="SWAMN">
      <g fill="none" stroke="#F0F8FF" stroke-width="3.1" stroke-linecap="round" stroke-linejoin="round">
        <path d="M18,5 H7 C4,5 2.5,6.5 2.5,8.7 C2.5,11 4,12 7,12 H15 C18,12 19.5,13.2 19.5,15.5 C19.5,17.8 18,19.2 15,19.2 H3"/>
        <path d="M25,4.8 L30.5,19.2 L36.5,7.8 L42.5,19.2 L48,4.8"/>
        <path d="M53.5,19.2 L62.5,4.8 L71.5,19.2"/>
        <path d="M77,19.2 L77,4.8 L86,15 L95,4.8 L95,19.2"/>
        <path d="M101,19.2 L101,4.8 L114.5,19.2 L114.5,4.8"/>
      </g>
      <circle cx="62.5" cy="17" r="2.6" fill="#14C8F7"/>
    </svg>
    <span class="badge" id="link-badge" style="cursor:pointer;" title="Tap to switch LoRa / ESP-NOW" onclick="setView('nav')">ESP-NOW</span>
    <button id="btn-fs" class="btn-xs" onclick="toggleFs()">FULL</button>
  </div>
  <div class="sw-grp">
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
  <!-- LEFT: DRIVE -->
  <div class="panel-drive panel-card">
    <div class="sub-sw">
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
        <button class="btn-dp" id="b-stop" style="background:#450A0A;border-color:#991B1B;">&#9632;</button>
        <button class="btn-dp" id="b-right">&#9654;<span>R</span></button>
      </div>
      <div class="dpad-row"><button class="btn-dp" id="b-rev">&#9660;<span>REV</span></button></div>
    </div>
    <div class="meters">
      <div class="mbox"><span>L</span><span id="d-left" class="mval">0%</span></div>
      <div class="mbox"><span>R</span><span id="d-right" class="mval">0%</span></div>
    </div>
  </div>

  <!-- CENTER: MAP / MISSION / NAV & FAILSAFE -->
  <div class="vp-panel">
    <div id="fs-banner" class="fs-banner">
      <span id="fs-b-txt">FAILSAFE ACTIVE</span>
      <button class="btn-xs" style="background:#040D1C;border-color:#fff;color:#fff;" onclick="resumeManual()">Manual</button>
    </div>
    <div class="vp-stage">
    <div id="map-viewport" class="vp-box">
      <canvas id="radar-canvas"></canvas>
      <div id="leaflet-map"></div>
      <div class="hud-ov">
        <div class="htag"><span class="hlbl">GPS</span><span id="hud-fix" class="hval" style="color:#ef4444;">SEARCH</span></div>
        <div class="htag"><span class="hlbl">HDG</span><span id="hud-hdg" class="hval">--&deg;</span></div>
        <div class="htag"><span class="hlbl">SPD</span><span id="hud-spd" class="hval">0.0</span></div>
        <div class="htag"><span class="hlbl">HOME</span><span id="hud-home" class="hval">--</span></div>
        <div class="htag"><span class="hlbl">TRAIL</span><span id="hud-dist" class="hval">0m</span></div>
        <div class="htag"><span class="hlbl">MODE</span><span id="hud-mode" class="hval">MANUAL</span></div>
      </div>
      <div class="fabs">
        <button class="fab" title="Center Boat" onclick="centerBoat()">&#127919;</button>
        <button class="fab" id="fab-wp" title="Tap Map/Radar to Add Waypoint" onclick="toggleWpTap()">&#128204;</button>
        <button class="fab" title="Zoom In" onclick="zoomMap(1.4)">+</button>
        <button class="fab" title="Zoom Out" onclick="zoomMap(0.7)">-</button>
        <button class="fab" id="fab-layer" title="Map / Offline Radar" onclick="toggleLayer()">R</button>
      </div>
      <div id="wp-inspect" class="wp-inspect">
        <div class="nrow" style="justify-content:space-between;">
          <b id="wi-title" style="font-size:11px;color:var(--aqua);">W1</b>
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
        <span id="wq-stat" class="nstat" style="color:var(--txt);">TAP MAP/RADAR TO ADD WP</span>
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
          <h4><span>Phone Waypoint Builder</span><span id="wp-route-stat" style="color:var(--txt);font-family:monospace;">0/32 | 0m</span></h4>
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
          <h4>Quick Pattern Generator</h4>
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
            <span class="nstat">Pts/Pass:</span><input id="pat-cnt" class="nin" style="width:54px;" type="number" value="6" min="2" max="16">
          </div>
          <div class="nrow">
            <button class="nb p" onclick="genPattern(true)">Generate (Replace)</button>
            <button class="nb ok" onclick="genPattern(false)">Append Pattern</button>
          </div>

          <h4 style="margin-top:4px;">Saved Presets (Offline)</h4>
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
          <h4><span>5-Min Idle RTH &amp; Failsafe Shield</span><span id="fs-reason-lbl" style="color:var(--aqua);">NONE</span></h4>
          <div class="nrow" style="justify-content:space-between;">
            <span class="nstat">Idle RTH: <b id="fs-idle-txt" style="color:var(--aqua);">05:00</b></span>
            <span class="nstat">Link RTH: <b id="fs-link-txt" style="color:var(--txt);">--</b></span>
            <button class="nb ok" onclick="pingIdle()">I'm Here (Reset)</button>
          </div>
          <div class="fs-meter"><div id="fs-idle-bar" class="fs-fill"></div></div>
          <div class="nrow">
            <span class="nstat">Idle Auto-RTH:</span>
            <button class="nb fs-id" data-s="60" onclick="setIdlePreset(60)">1m</button>
            <button class="nb fs-id" data-s="180" onclick="setIdlePreset(180)">3m</button>
            <button class="nb fs-id act" data-s="300" onclick="setIdlePreset(300)">5m</button>
            <button class="nb fs-id" data-s="600" onclick="setIdlePreset(600)">10m</button>
            <button class="nb fs-id" data-s="0" onclick="setIdlePreset(0)">OFF</button>
          </div>
          <div class="nrow">
            <span class="nstat">Link RTH(s):</span><input id="in-link-s" class="nin" style="width:54px;" type="number" value="60" min="0" max="600">
            <span class="nstat">Low-Bat(V):</span><input id="in-vbat-v" class="nin" style="width:54px;" type="number" value="0" min="0" max="25" step="0.1" title="0=OFF, e.g. 10.8V">
            <button class="nb" onclick="setVbatPreset(0)">OFF</button>
            <button class="nb" onclick="setVbatPreset(10.8)">10.8V</button>
            <button class="nb" onclick="setVbatPreset(11.1)">11.1V</button>
          </div>
          <div class="nrow">
            <label class="tog"><input type="checkbox" id="chk-auto-home" checked onchange="sendFsFlag('auto_home',this.checked)"> Auto-Home</label>
            <label class="tog"><input type="checkbox" id="chk-fs-mrth" checked onchange="sendFsFlag('mission_rth',this.checked)"> Mission RTH</label>
            <label class="tog"><input type="checkbox" id="chk-fs-loop" onchange="sendFsFlag('mission_loop',this.checked)"> Loop</label>
            <label class="tog"><input type="checkbox" id="chk-gps-hold" checked onchange="sendFsFlag('gps_loss_hold',this.checked)"> GPS-Loss Hold</label>
          </div>
          <div class="nrow">
            <button class="nb p" onclick="sendFailsafe()">Apply Failsafe Config</button>
          </div>
        </div>

        <div class="ncard">
          <h4>Helm Assist &amp; Useful Commands</h4>
          <div class="nrow">
            <button class="nb p" onclick="sendMode('rth')">Come Home Now (RTH)</button>
            <button class="nb" onclick="resumeManual()">Resume Manual</button>
          </div>
          <div class="nrow">
            <span class="nstat">Trim: <b id="trim-val" style="color:var(--aqua);">0</b></span>
            <input id="in-trim" type="range" min="-20" max="20" value="0" style="flex:1;" oninput="previewTrim(this.value)" onchange="applyTrim(this.value)">
            <button class="nb" onclick="applyTrim(0)">0</button>
          </div>
          <div class="nrow">
            <span class="nstat">Hdg Hold:</span>
            <input id="in-hdg" class="nin" style="width:62px;" type="number" value="-1" min="-1" max="359" title="-1 = Current Hdg">
            <button class="nb" onclick="setCurHdgInput()">Cur</button>
            <button class="nb ok" onclick="cmdHdgHold()">Hold Hdg</button>
            <button class="nb p" onclick="cmdCruise()">Cruise Fwd</button>
          </div>
          <div class="nrow">
            <span class="nstat">Orbit R(m):</span>
            <input id="in-orbit-r" class="nin" style="width:56px;" type="number" value="8" min="2" max="100">
            <button class="nb ok" onclick="cmdOrbit('boat')">Orbit Boat</button>
            <button class="nb" onclick="cmdOrbit('home')">Orbit Home</button>
          </div>
          <div class="nrow">
            <span class="nstat">Anchor(m):</span>
            <input id="in-loiter-r" class="nin" style="width:54px;" type="number" value="2" min="1" max="30">
            <button class="nb ok" onclick="sendMode('loiter')">Drop Anchor</button>
          </div>
          <div class="nrow">
            <span class="nstat">Fence(m):</span>
            <input id="in-fence-r" class="nin" style="width:58px;" type="number" value="60" min="10" max="500">
            <button class="nb w" onclick="sendMode('fence_on')">Arm Fence</button>
            <button class="nb" onclick="sendMode('fence_off')">Fence Off</button>
          </div>
        </div>

        <div class="ncard">
          <h4>Compass Cal &amp; Boat Front Align</h4>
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
          <h4>Radio Link (LoRa &harr; ESP-NOW)</h4>
          <div class="nstat">Active Link: <b id="link-cur-lbl" style="color:var(--aqua);">ESP-NOW</b></div>
          <div class="nrow">
            <button class="nb p" id="b-lnk-lora" onclick="switchRadioLink('lora', false)">Switch Both &rarr; LoRa</button>
            <button class="nb ok" id="b-lnk-esp" onclick="switchRadioLink('espnow', false)">Switch Both &rarr; ESP-NOW</button>
          </div>
          <div class="nrow">
            <button class="nb" onclick="switchRadioLink('lora', true)">Remote Only &rarr; LoRa</button>
            <button class="nb" onclick="switchRadioLink('espnow', true)">Remote Only &rarr; ESP-NOW</button>
          </div>
          <div class="nstat">Switch Both commands Boat first, then Remote. Use Remote Only if Boat &amp; Remote are out of sync.</div>
        </div>

        <div class="ncard">
          <h4>Wi-Fi Router / Hotspot (for Google Maps)</h4>
          <div class="nstat">Status: <b id="sta-stat" style="color:var(--dim);">Disconnected</b></div>
          <div class="nstat" id="sta-link-row" style="display:none;">Open: <a id="sta-ip-lnk" href="#" style="color:var(--aqua);font-weight:800;">--</a> &bull; <a href="http://swamn.local" style="color:var(--aqua);font-weight:800;">swamn.local</a></div>
          <div class="nrow">
            <input class="ninp" id="in-sta-ssid" type="text" placeholder="Wi-Fi SSID" style="flex:1;min-width:90px;">
            <input class="ninp" id="in-sta-pass" type="password" placeholder="Password" style="flex:1;min-width:90px;">
          </div>
          <div class="nrow">
            <button class="nb p" onclick="wifiConnect()">Connect &amp; Save</button>
            <button class="nb bad" onclick="wifiDisconnect()">Disconnect</button>
          </div>
          <div class="nstat">Connects ESP32 to your router/phone hotspot so you can open the dashboard with internet for Google Maps.</div>
        </div>
      </div>
    </div>
    <div id="toast" class="toast"></div>
    </div>
  </div>

  <!-- RIGHT: ACTIONS -->
  <div class="panel-actions panel-card">
    <button class="btn-em" onclick="emergencyStop()">ALL-STOP</button>
    <div class="sbar">
      <div class="stitle"><span>SPEED LIMIT</span><b id="spd-lbl" style="color:var(--aqua);">40%</b></div>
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
  </div>
</div>

<script>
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

// ── WebSocket + HTTP Bridge ──────────────────────────────────────────
function connectWs(){
  try{
    ws = new WebSocket(`ws://${location.hostname || '192.168.4.1'}:81`);
    ws.onopen  = () => { wsOk = true; };
    ws.onclose = () => { wsOk = false; setTimeout(connectWs, 1500); };
    ws.onerror = () => { wsOk = false; };
    ws.onmessage = (ev) => {
      try { handleTelemetry(JSON.parse(ev.data)); } catch(_){}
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

// ── Fullscreen & View Switcher ───────────────────────────────────────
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
  document.getElementById('sw-map').classList.toggle('active', v==='map');
  document.getElementById('sw-mis').classList.toggle('active', v==='mission');
  document.getElementById('sw-nav').classList.toggle('active', v==='nav');
  document.getElementById('map-viewport').style.display = (v==='map') ? 'block' : 'none';
  document.getElementById('mission-viewport').style.display = (v==='mission') ? 'block' : 'none';
  document.getElementById('nav-viewport').style.display = (v==='nav') ? 'block' : 'none';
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
document.addEventListener('visibilitychange', ()=>{ if(document.hidden) forceReleaseControls(); });

function moveJoy(e, force=false){
  const dx = e.clientX - jCX, dy = e.clientY - jCY;
  const dist = Math.min(Math.hypot(dx, dy), jR), ang = Math.atan2(dy, dx);
  const kx = Math.cos(ang)*dist, ky = Math.sin(ang)*dist;
  joyKnob.style.transform = `translate(calc(-50% + ${kx}px),calc(-50% + ${ky}px))`;
  if(dist < 4){ sendDrive(0, 0, true); return; }
  const nx = kx / jR, ny = -ky / jR;
  let l = Math.max(-100, Math.min(100, (ny + nx*0.75)*maxSpeed));
  let r = Math.max(-100, Math.min(100, (ny - nx*0.75)*maxSpeed));
  sendDrive(l, r, force);
}

function setInput(m){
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
bindDpad('b-left',  ()=>[-maxSpeed, maxSpeed]);
bindDpad('b-right', ()=>[maxSpeed,-maxSpeed]);
document.getElementById('b-stop').addEventListener('click', emergencyStop);

// Optional Desktop Keyboard Driving (does not interfere with touch)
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
  const l = Math.max(-100, Math.min(100, (thr + str*0.8)*maxSpeed));
  const r = Math.max(-100, Math.min(100, (thr - str*0.8)*maxSpeed));
  sendDrive(l, r, true);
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
  document.getElementById('d-left').innerText = tl + '%';
  document.getElementById('d-right').innerText = tr + '%';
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
  document.getElementById('d-left').innerText = '0%';
  document.getElementById('d-right').innerText = '0%';
  const seq = ++driveSeq;
  sendJson({op:'drive', l:0, r:0, estop:0, seq}, `/api/drive?left=0&right=0&sid=${driveSid}&seq=${seq}`);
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
  document.getElementById('d-left').innerText = '0%';
  document.getElementById('d-right').innerText = '0%';
  const seq = ++driveSeq;
  sendJson({op:'drive', l:0, r:0, estop:1, seq}, `/api/stop?sid=${driveSid}&seq=${seq}`);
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
    sendJson({op:'mode', mode:'rth'}, '/api/rth');
    toast('Return-To-Home Engaged');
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
    fetch('/api/waypoints/clear').then(async()=>{
      for(let i=0;i<missionWps.length;i++){
        await fetch(`/api/waypoints/add?lat=${missionWps[i].lat}&lon=${missionWps[i].lon}&idx=${i}&total=${missionWps.length}`);
      }
      await fetch(`/api/waypoints/start?rth_end=${missionRth?1:0}&loop=${missionLoop?1:0}`);
    }).catch(()=>{});
  }
  wpTapMode = false;
  document.getElementById('fab-wp').classList.remove('on');
  setView('map');
  updateWpUi();
  toast(`Launching ${missionWps.length} WPs`);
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
  }, (err)=>{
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
  document.getElementById('wi-title').innerText = `Waypoint W${i+1} / ${missionWps.length}`;
  document.getElementById('wi-info').innerText = `${wp.lat.toFixed(6)}, ${wp.lon.toFixed(6)}\nLeg: ${dPrev} | From Boat: ${dBoat}`;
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
      <div><span class="wp-tag">W${i+1}</span> ${wp.lat.toFixed(5)},${wp.lon.toFixed(5)} <span style="color:var(--dim);">+${leg}</span></div>
      <div class="nrow" style="gap:2px;">
        <button class="btn-xs" onclick="moveWp(${i},-1)">&#9650;</button>
        <button class="btn-xs" onclick="moveWp(${i},1)">&#9660;</button>
        <button class="btn-xs" onclick="focusWp(${i})">&#9678;</button>
        <button class="btn-xs" style="color:#FCA5A5;" onclick="delWp(${i})">&#10005;</button>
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
      const dpr = window.devicePixelRatio||1, w=canvas.width/dpr, h=canvas.height/dpr;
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
    if(st){ st.innerText='Disconnected'; st.style.color='var(--dim)'; }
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
      staStat.style.color = '#34E8B6';
      if(staLnk){ staLnk.innerText = 'http://' + g.sta_ip; staLnk.href = 'http://' + g.sta_ip; }
      if(staRow) staRow.style.display = 'block';
    } else if(g.sta_ssid){
      staStat.innerText = `Connecting to ${g.sta_ssid}...`;
      staStat.style.color = '#FBBF24';
      if(staRow) staRow.style.display = 'none';
    } else {
      staStat.innerText = 'Disconnected';
      staStat.style.color = 'var(--dim)';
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
  else if(g.mission_active) modeTxt=`WP ${(g.wp_idx||0)+1}/${g.wp_total||0}`;
  document.getElementById('hud-mode').innerText = modeTxt;
  document.getElementById('b-rth').classList.toggle('on', !!g.rth_active);
  document.getElementById('b-anc').classList.toggle('on', !!g.loiter_active);
  document.getElementById('b-hh').classList.toggle('on', g.extra_mode==='hdg_hold');

  // Show actual boat thruster % when autonomous mode is active and user isn't manually driving
  const autoAct = !!g.rth_active || !!g.loiter_active || !!g.mission_active || !!g.orbit_active || (g.extra_mode && g.extra_mode!=='none');
  if(!jAct && !activeDir && !keyDriving && autoAct && g.left!==undefined && g.right!==undefined){
    document.getElementById('d-left').innerText = g.left + '%';
    document.getElementById('d-right').innerText = g.right + '%';
  }

  // Failsafe & Idle Auto-RTH Sync (update inputs only when boat value changes)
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

  if(g.home_set && g.home_lat && g.home_lon){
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
    fixEl.innerText = `SRCH(${g.sats||0})`; fixEl.style.color = '#ef4444';
    if(vessel) vessel.heading = hdg;
    if(curLayer==='radar') renderRadar(); else updateLeaflet();
    return;
  }
  fixEl.innerText = `${g.sats}sat`; fixEl.style.color = '#34E8B6';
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

// ── Offline Vector Radar (Equirectangular + Inverse Tap-to-Place/Inspect) ──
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

  // Crosshair & range rings
  ctx.strokeStyle='rgba(21,54,99,.75)'; ctx.lineWidth=1;
  ctx.beginPath(); ctx.moveTo(cx,0); ctx.lineTo(cx,h); ctx.moveTo(0,cy); ctx.lineTo(w,cy); ctx.stroke();
  ctx.font='9px monospace'; ctx.fillStyle='#5A82B0';
  [10,25,50,100,200,500].forEach(rm=>{
    const rp = rm*rZoom;
    if(rp>12 && rp<Math.max(w,h)*1.5){
      ctx.beginPath(); ctx.arc(cx,cy,rp,0,Math.PI*2); ctx.stroke();
      ctx.fillText(rm+'m', cx+rp+3, cy-2);
    }
  });
  ctx.fillStyle='#2CE0FF'; ctx.fillText('N', cx-3, 13);

  if(!ref){
    ctx.fillStyle='#85A8D0'; ctx.textAlign='center';
    ctx.fillText('Waiting for GPS Fix or Home (or +Phone GPS)...', w/2, h/2);
    ctx.textAlign='start'; return;
  }

  // Geofence circle
  if(lastTlm.fence_active && homePt){
    const fR = Math.max(10, parseFloat(document.getElementById('in-fence-r').value || '60')) * rZoom;
    const hp = ll2px(homePt.lat, homePt.lon, cla, clo, w, h);
    ctx.save(); ctx.setLineDash([5,4]); ctx.strokeStyle = lastTlm.fence_breach ? '#EF4444' : '#F59E0B';
    ctx.lineWidth=1.5; ctx.beginPath(); ctx.arc(hp.x, hp.y, fR, 0, Math.PI*2); ctx.stroke(); ctx.restore();
  }
  // Orbit target ring
  if((lastTlm.orbit_active || lastTlm.extra_mode==='orbit') && (orbitPt || homePt || vessel)){
    const oc = orbitPt || homePt || vessel;
    const op = ll2px(oc.lat, oc.lon, cla, clo, w, h);
    ctx.save(); ctx.setLineDash([4,4]); ctx.strokeStyle='#2CE0FF'; ctx.lineWidth=1.5;
    ctx.beginPath(); ctx.arc(op.x, op.y, orbitRadM*rZoom, 0, Math.PI*2); ctx.stroke(); ctx.restore();
  }

  // Boat Trail
  if(trail.length>1){
    ctx.beginPath(); ctx.strokeStyle='#14C8F7'; ctx.lineWidth=2.5;
    trail.forEach((p,i)=>{ const pt=ll2px(p.lat,p.lon,cla,clo,w,h); i?ctx.lineTo(pt.x,pt.y):ctx.moveTo(pt.x,pt.y); });
    ctx.stroke();
  }

  // Mission Route Path
  if(missionWps.length>0){
    const orig = vessel || homePt;
    if(orig){
      const op = ll2px(orig.lat, orig.lon, cla, clo, w, h);
      const w0 = ll2px(missionWps[0].lat, missionWps[0].lon, cla, clo, w, h);
      ctx.save(); ctx.setLineDash([4,4]); ctx.strokeStyle='rgba(245,158,11,.6)'; ctx.lineWidth=1.5;
      ctx.beginPath(); ctx.moveTo(op.x,op.y); ctx.lineTo(w0.x,w0.y); ctx.stroke(); ctx.restore();
    }
    if(missionWps.length>1){
      ctx.beginPath(); ctx.strokeStyle='#FBBF24'; ctx.lineWidth=2.2;
      missionWps.forEach((wp,i)=>{ const pt=ll2px(wp.lat,wp.lon,cla,clo,w,h); i?ctx.lineTo(pt.x,pt.y):ctx.moveTo(pt.x,pt.y); });
      ctx.stroke();
      const last = ll2px(missionWps[missionWps.length-1].lat, missionWps[missionWps.length-1].lon, cla, clo, w, h);
      const retPt = (missionLoop && missionWps.length>1) ? missionWps[0] : (missionRth && homePt ? homePt : null);
      if(retPt){
        const rp = ll2px(retPt.lat, retPt.lon, cla, clo, w, h);
        ctx.save(); ctx.setLineDash([4,4]); ctx.strokeStyle = missionLoop ? '#2CE0FF' : '#34E8B6';
        ctx.beginPath(); ctx.moveTo(last.x,last.y); ctx.lineTo(rp.x,rp.y); ctx.stroke(); ctx.restore();
      }
    }
    missionWps.forEach((wp,i)=>{
      const pt=ll2px(wp.lat,wp.lon,cla,clo,w,h);
      const isTarget = !!lastTlm.mission_active && i === (lastTlm.wp_idx||0);
      if(i===inspIdx || isTarget){
        ctx.strokeStyle = i===inspIdx ? '#2CE0FF' : '#10D9A0'; ctx.lineWidth=2;
        ctx.beginPath(); ctx.arc(pt.x, pt.y, 11, 0, Math.PI*2); ctx.stroke();
      }
      ctx.fillStyle = isTarget ? '#10D9A0' : '#F59E0B';
      ctx.beginPath(); ctx.arc(pt.x,pt.y,6.5,0,Math.PI*2); ctx.fill();
      ctx.fillStyle='#030A16'; ctx.font='bold 8px sans-serif'; ctx.textAlign='center';
      ctx.fillText(String(i+1), pt.x, pt.y+3);
      ctx.textAlign='start'; ctx.fillStyle='#FDE68A'; ctx.font='9px monospace';
      ctx.fillText('W'+(i+1), pt.x+9, pt.y+3);
    });
  }

  if(homePt){
    const hp=ll2px(homePt.lat,homePt.lon,cla,clo,w,h);
    ctx.fillStyle='#EF4444'; ctx.beginPath(); ctx.arc(hp.x,hp.y,6,0,Math.PI*2); ctx.fill();
    ctx.strokeStyle='#fff'; ctx.lineWidth=1.5; ctx.stroke();
    ctx.fillStyle='#FCA5A5'; ctx.font='bold 9px monospace'; ctx.fillText('HOME',hp.x+8,hp.y+3);
  }
  if(vessel){
    const vp=ll2px(vessel.lat,vessel.lon,cla,clo,w,h);
    const rad=(vessel.heading||0)*Math.PI/180;
    ctx.save(); ctx.translate(vp.x,vp.y); ctx.rotate(rad);
    // Forward heading sightline + arrow
    ctx.strokeStyle='rgba(44,224,255,.75)'; ctx.lineWidth=1.6; ctx.setLineDash([4,4]);
    ctx.beginPath(); ctx.moveTo(0,-14); ctx.lineTo(0,-54); ctx.stroke(); ctx.setLineDash([]);
    ctx.fillStyle='#2CE0FF';
    ctx.beginPath(); ctx.moveTo(0,-24); ctx.lineTo(4,-17); ctx.lineTo(-4,-17); ctx.closePath(); ctx.fill();
    // Top-down tapered boat hull with flat stern
    ctx.fillStyle='#005BB5'; ctx.strokeStyle='#2CE0FF'; ctx.lineWidth=2;
    ctx.beginPath();
    ctx.moveTo(0,-15); ctx.lineTo(8,-4); ctx.lineTo(7,12); ctx.lineTo(-7,12); ctx.lineTo(-8,-4);
    ctx.closePath(); ctx.fill(); ctx.stroke();
    // Bright bow nose & center deck line
    ctx.fillStyle='#FFFFFF';
    ctx.beginPath(); ctx.moveTo(0,-15); ctx.lineTo(4,-7); ctx.lineTo(-4,-7); ctx.closePath(); ctx.fill();
    // Port (red) / Starboard (green) stern accents
    ctx.fillStyle='#EF4444'; ctx.fillRect(-6,9,4,3);
    ctx.fillStyle='#10D9A0'; ctx.fillRect(2,9,4,3);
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
  if(fb) fb.innerText='R';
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
    lLine    = L.polyline([],{color:'#14C8F7',weight:3.5,opacity:.95}).addTo(lMap);
    lRoute   = L.polyline([],{color:'#FBBF24',weight:2.5,opacity:.9}).addTo(lMap);
    lRetLine = L.polyline([],{color:'#34E8B6',weight:2,dashArray:'5,5',opacity:.8}).addTo(lMap);
    lHdgRay  = L.polyline([],{color:'#2CE0FF',weight:2.2,dashArray:'5,5',opacity:.85}).addTo(lMap);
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
  if(lRoute){
    lRoute.setLatLngs(missionWps.map(w=>[w.lat,w.lon]));
  }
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
      const bg = i===inspIdx ? '#2CE0FF' : (isTgt ? '#10D9A0' : '#F59E0B');
      const ic = L.divIcon({className:'',html:`<div style="background:${bg};color:#030A16;border:2px solid #fff;border-radius:50%;width:22px;height:22px;font-size:10px;font-weight:900;display:flex;align-items:center;justify-content:center;box-shadow:0 2px 6px rgba(0,0,0,.6);">${i+1}</div>`,iconSize:[22,22],iconAnchor:[11,11]});
      const mk = L.marker([wp.lat,wp.lon],{icon:ic,draggable:true}).addTo(lWps);
      mk.on('click', (ev)=>{ L.DomEvent.stopPropagation(ev); showWpInspect(i); });
      mk.on('dragend', (ev)=>{ const p = ev.target.getLatLng(); missionWps[i] = {lat:Number(p.lat.toFixed(7)), lon:Number(p.lng.toFixed(7))}; updateWpUi(); });
    });
  }
  if(lastTlm.fence_active && homePt){
    const fR = Math.max(10, parseFloat(document.getElementById('in-fence-r').value || '60'));
    const col = lastTlm.fence_breach ? '#EF4444' : '#F59E0B';
    if(!lFence) lFence = L.circle([homePt.lat,homePt.lon],{radius:fR,color:col,weight:1.5,dashArray:'5,5',fillOpacity:.04}).addTo(lMap);
    else { lFence.setLatLng([homePt.lat,homePt.lon]); lFence.setRadius(fR); lFence.setStyle({color:col}); }
  } else if(lFence){ lMap.removeLayer(lFence); lFence = null; }
  if((lastTlm.orbit_active || lastTlm.extra_mode==='orbit') && (orbitPt || homePt || vessel)){
    const oc = orbitPt || homePt || vessel;
    if(!lOrbit) lOrbit = L.circle([oc.lat,oc.lon],{radius:orbitRadM,color:'#2CE0FF',weight:1.5,dashArray:'4,4',fillOpacity:.05}).addTo(lMap);
    else { lOrbit.setLatLng([oc.lat,oc.lon]); lOrbit.setRadius(orbitRadM); }
  } else if(lOrbit){ lMap.removeLayer(lOrbit); lOrbit = null; }

  if(vessel){
    const h = vessel.heading||0;
    const hRad = h * Math.PI / 180;
    const dLat = (25.0 * Math.cos(hRad)) / 111132.0;
    const dLon = (25.0 * Math.sin(hRad)) / (111320.0 * Math.max(0.01, Math.cos(vessel.lat * Math.PI / 180)));
    if(lHdgRay) lHdgRay.setLatLngs([[vessel.lat, vessel.lon], [vessel.lat + dLat, vessel.lon + dLon]]);
    const boatSvg = `<svg width="38" height="38" viewBox="0 0 38 38" style="transform:rotate(${h}deg);filter:drop-shadow(0 0 6px rgba(44,224,255,.75));"><line x1="19" y1="10" x2="19" y2="2" stroke="#2CE0FF" stroke-width="2.2" stroke-linecap="round"/><polygon points="15,7 19,1 23,7" fill="#FFFFFF"/><path d="M19 8 L27 19 L25 32 L13 32 L11 19 Z" fill="#0066CC" stroke="#2CE0FF" stroke-width="2" stroke-linejoin="round"/><polygon points="19,8 23,16 15,16" fill="#FFFFFF" opacity="0.9"/><rect x="13" y="29" width="4" height="3" rx="1" fill="#EF4444"/><rect x="21" y="29" width="4" height="3" rx="1" fill="#10D9A0"/></svg>`;
    const icon = L.divIcon({className:'',html:boatSvg,iconSize:[38,38],iconAnchor:[19,19]});
    if(!lBoat) lBoat = L.marker([vessel.lat,vessel.lon],{icon}).addTo(lMap);
    else { lBoat.setLatLng([vessel.lat,vessel.lon]); lBoat.setIcon(icon); }
  }
  if(homePt){
    if(!lHome){
      const hi = L.divIcon({className:'',html:`<div style="background:#EF4444;color:#fff;border-radius:50%;width:18px;height:18px;border:2px solid #fff;font-size:10px;font-weight:900;display:flex;align-items:center;justify-content:center;">H</div>`,iconSize:[18,18],iconAnchor:[9,9]});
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
  if(typeof requestAnimationFrame==='function') requestAnimationFrame(resizeRadar);
  setTimeout(resizeRadar, 120);
  refreshPresetSelect(); connectWs(); renderIdleHud();
  fetch('/api/gps').then(r=>r.json()).then(handleTelemetry).catch(()=>{});
});
</script>
</body>
</html>
)SWAMN_HTML";
