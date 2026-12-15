#!/usr/bin/env python3
"""Local Banana Navy approval panel for Obsidian Inbox triage."""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import subprocess
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from triage_inbox import call_ollama, load_state, render_report, source_id


DEFAULT_VAULT = "/Users/svetlana/Documents/Obsidian Vault"
DEFAULT_PORT = 8765
DEFAULT_OLLAMA_URL = "http://127.0.0.1:11434"
DEFAULT_OLLAMA_MODEL = "qwen3.6:latest"


HTML_PAGE = r"""<!doctype html>
<html lang="fr">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Banana Navy — Inbox review</title>
  <style>
    :root {
      --navy: #10233f;
      --navy-soft: #26456d;
      --blue: #2563eb;
      --blue-light: #dce8ff;
      --cyan: #22d3ee;
      --red: #c2415d;
      --ink: #17233a;
      --muted: #6b7b96;
      --line: rgba(37, 99, 235, .13);
      --panel: rgba(255,255,255,.86);
      --shadow: 0 24px 70px rgba(32, 75, 135, .16);
    }
    * { box-sizing: border-box; }
    body {
      margin: 0;
      min-height: 100vh;
      color: var(--ink);
      font: 15px/1.55 -apple-system, BlinkMacSystemFont, "SF Pro Display",
        "SF Pro Text", Inter, ui-sans-serif, system-ui, sans-serif;
      background:
        radial-gradient(circle at 8% 8%, rgba(37,99,235,.16), transparent 31rem),
        radial-gradient(circle at 92% 18%, rgba(34,211,238,.14), transparent 27rem),
        linear-gradient(135deg, #f8fbff 0%, #edf4ff 52%, #ffffff 100%);
    }
    body::before {
      content: "";
      position: fixed;
      inset: 0;
      pointer-events: none;
      opacity: .35;
      background-image: linear-gradient(rgba(37,99,235,.04) 1px, transparent 1px),
        linear-gradient(90deg, rgba(37,99,235,.04) 1px, transparent 1px);
      background-size: 32px 32px;
      mask-image: linear-gradient(to bottom, black, transparent 78%);
    }
    .shell { width: min(1120px, calc(100% - 40px)); margin: 0 auto; padding: 28px 0 48px; }
    .topbar { display:flex; align-items:center; justify-content:space-between; gap:20px; margin-bottom: 48px; }
    .brand { display:flex; align-items:center; gap:12px; color:var(--navy); font-weight:800; letter-spacing:-.02em; }
    .brand-mark {
      width:42px; height:42px; display:grid; place-items:center; border-radius:14px;
      background: linear-gradient(145deg, #fff, #dce8ff); box-shadow: 0 9px 22px rgba(37,99,235,.18);
      font-size: 22px;
    }
    .brand small { display:block; color:var(--muted); font-size:11px; font-weight:700; letter-spacing:.11em; text-transform:uppercase; }
    .status { display:flex; align-items:center; gap:8px; padding:9px 13px; border:1px solid var(--line); border-radius:999px; background:rgba(255,255,255,.66); color:var(--navy-soft); font-size:12px; font-weight:700; }
    .status-dot { width:8px; height:8px; border-radius:50%; background:var(--cyan); box-shadow:0 0 0 5px rgba(34,211,238,.13); }
    .hero { display:flex; align-items:flex-end; justify-content:space-between; gap:20px; margin-bottom:28px; }
    .eyebrow { color:var(--blue); font-size:12px; font-weight:800; letter-spacing:.12em; text-transform:uppercase; }
    h1 { margin:8px 0 0; max-width:750px; color:var(--navy); font-size:clamp(32px, 5vw, 58px); line-height:1.04; letter-spacing:-.06em; }
    .hero-copy { max-width:570px; margin:16px 0 0; color:var(--muted); font-size:16px; }
    .layout { display:grid; grid-template-columns:minmax(0, 1.5fr) minmax(270px, .75fr); gap:20px; }
    .card { position:relative; overflow:hidden; border:1px solid rgba(255,255,255,.8); border-radius:28px; background:var(--panel); box-shadow:var(--shadow); backdrop-filter: blur(18px); }
    .main-card { padding:32px; }
    .main-card::after { content:""; position:absolute; width:230px; height:230px; right:-100px; top:-105px; border-radius:50%; background:rgba(34,211,238,.12); pointer-events:none; }
    .card-kicker { display:flex; align-items:center; justify-content:space-between; gap:12px; color:var(--muted); font-size:12px; font-weight:800; letter-spacing:.08em; text-transform:uppercase; }
    .pill { padding:6px 10px; border-radius:999px; background:var(--blue-light); color:var(--blue); font-size:11px; letter-spacing:.02em; text-transform:none; }
    .idea-title { margin:26px 0 10px; color:var(--navy); font-size:clamp(25px, 3.2vw, 40px); line-height:1.08; letter-spacing:-.045em; }
    .source { color:var(--muted); font-family:ui-monospace, SFMono-Regular, Menlo, monospace; font-size:12px; }
    .summary-box { margin:28px 0 20px; padding:21px 22px; border-radius:20px; background:linear-gradient(135deg, rgba(220,232,255,.74), rgba(255,255,255,.76)); border:1px solid rgba(37,99,235,.09); }
    .summary-label { color:var(--blue); font-size:11px; font-weight:800; letter-spacing:.1em; text-transform:uppercase; }
    .summary { margin:7px 0 0; color:var(--navy); font-size:19px; line-height:1.35; letter-spacing:-.02em; }
    .meta-grid { display:grid; grid-template-columns:repeat(2, minmax(0,1fr)); gap:12px; margin:18px 0 28px; }
    .meta { padding:14px; border:1px solid var(--line); border-radius:16px; background:rgba(255,255,255,.62); }
    .meta-label { color:var(--muted); font-size:11px; font-weight:800; letter-spacing:.07em; text-transform:uppercase; }
    .meta-value { margin-top:4px; color:var(--navy); font-weight:700; }
    .actions { display:flex; flex-wrap:wrap; gap:10px; padding-top:22px; border-top:1px solid var(--line); }
    button { border:0; cursor:pointer; font:inherit; font-weight:800; transition:transform .18s ease, box-shadow .18s ease, opacity .18s ease; }
    button:hover { transform:translateY(-2px); }
    button:disabled { cursor:wait; opacity:.5; transform:none; }
    .btn { display:inline-flex; align-items:center; justify-content:center; gap:8px; min-height:46px; padding:0 16px; border-radius:14px; }
    .btn-primary { color:#fff; background:linear-gradient(135deg, #2563eb, #1746bb); box-shadow:0 10px 24px rgba(37,99,235,.25); }
    .btn-danger { color:#c2415d; background:#fff1f4; }
    .btn-ghost { color:var(--navy-soft); background:#f3f7ff; }
    .feedback { min-height:24px; margin:14px 0 0; color:var(--muted); font-size:13px; }
    .side { padding:24px; }
    .side-title { display:flex; align-items:center; gap:10px; color:var(--navy); font-weight:850; font-size:18px; letter-spacing:-.03em; }
    .side-copy { color:var(--muted); }
    .steps { display:grid; gap:12px; margin:24px 0 0; }
    .step { display:grid; grid-template-columns:30px 1fr; gap:10px; align-items:start; }
    .step-number { width:30px; height:30px; display:grid; place-items:center; border-radius:10px; background:var(--blue-light); color:var(--blue); font-weight:850; }
    .step strong { display:block; color:var(--navy); font-size:13px; }
    .step span { color:var(--muted); font-size:12px; }
    .empty { display:none; padding:42px 12px; text-align:center; }
    .empty-icon { font-size:48px; }
    .empty h2 { margin:12px 0 5px; color:var(--navy); }
    .empty p { margin:0; color:var(--muted); }
    @media (max-width: 760px) {
      .shell { width:min(100% - 24px, 620px); padding-top:16px; }
      .topbar { margin-bottom:34px; }
      .hero { display:block; }
      .layout { grid-template-columns:1fr; }
      .main-card { padding:22px; }
      .meta-grid { grid-template-columns:1fr; }
      .actions { display:grid; }
      .btn { width:100%; }
    }
  </style>
  <style>
    /* Reference visual: calm, white, editorial and intentionally emoji-free. */
    :root {
      --ink: #171717;
      --muted: #777;
      --line: #dedede;
      --soft: #f4f4f4;
      --red: #c64b4b;
    }
    body {
      color: var(--ink);
      background: #efefef;
      font-family: -apple-system, BlinkMacSystemFont, "SF Pro Display", "SF Pro Text",
        Inter, ui-sans-serif, system-ui, sans-serif;
    }
    body::before { display: none; }
    .shell { width: min(1120px, calc(100% - 48px)); padding: 24px 0 64px; }
    .topbar { margin: 0; padding: 0 2px; }
    .brand { width: 100%; justify-content: space-between; color: var(--ink); font-weight: 400; }
    .brand-mark, .brand small, .status { display: none; }
    .brand-wordmark {
      font-size: 27px;
      font-weight: 800;
      letter-spacing: -.055em;
      text-transform: lowercase;
    }
    .brand-context { color: #777; font-size: 23px; letter-spacing: -.035em; }
    .hero, .side { display: none; }
    .layout { display: block; }
    .card {
      border: 0;
      border-radius: 38px;
      background: #fff;
      box-shadow: 0 18px 55px rgba(0, 0, 0, .09);
      backdrop-filter: none;
    }
    .main-card {
      max-width: 955px;
      margin: 40px auto 0;
      padding: 22px 52px 38px;
    }
    .main-card::after { display: none; }
    .modal-handle {
      width: 70px;
      height: 7px;
      margin: 0 auto 30px;
      border-radius: 99px;
      background: #d3d3d3;
    }
    .modal-topbar { display: flex; align-items: flex-start; justify-content: space-between; gap: 20px; }
    .modal-kicker { color: #777; font-size: 24px; letter-spacing: -.035em; }
    .modal-tools { display: flex; align-items: center; gap: 24px; }
    .modal-close, .nav-button {
      display: grid;
      place-items: center;
      min-width: 30px;
      min-height: 30px;
      padding: 0;
      color: #111;
      background: transparent;
      font-size: 31px;
      font-weight: 300;
      line-height: 1;
    }
    .nav-button { color: #777; font-size: 38px; font-weight: 200; }
    .nav-button:disabled { color: #cfcfcf; cursor: default; opacity: 1; }
    .idea-title {
      max-width: 780px;
      margin: 22px 0 8px;
      color: #151515;
      font-size: clamp(34px, 4vw, 48px);
      font-weight: 500;
      line-height: 1.04;
      letter-spacing: -.055em;
    }
    .captured { color: #8a8a8a; font-size: 20px; letter-spacing: -.025em; }
    .source { display: none; }
    .summary-box {
      margin: 28px 0 26px;
      padding: 21px 31px 24px;
      border: 0;
      border-radius: 21px;
      background: var(--soft);
    }
    .summary-label {
      color: #777;
      font-size: 19px;
      font-weight: 400;
      letter-spacing: -.02em;
      text-transform: none;
    }
    .summary {
      margin: 10px 0 0;
      color: #242424;
      font-size: 23px;
      line-height: 1.35;
      letter-spacing: -.025em;
    }
    .proposal-heading {
      padding-top: 21px;
      border-top: 2px dashed #dedede;
      color: #858585;
      font-size: 20px;
      letter-spacing: -.025em;
    }
    .meta-grid {
      grid-template-columns: repeat(2, minmax(0, 1fr));
      gap: 0;
      margin: 17px 0 18px;
    }
    .meta {
      min-height: 74px;
      padding: 0 24px 0 0;
      border: 0;
      border-radius: 0;
      background: transparent;
    }
    .meta:nth-child(2) { padding: 0 0 0 60px; border-left: 2px dashed #dedede; }
    .meta:nth-child(n + 3) { display: none; }
    .meta-label {
      color: #858585;
      font-size: 18px;
      font-weight: 400;
      letter-spacing: -.02em;
      text-transform: none;
    }
    .meta-value {
      margin-top: 7px;
      color: #171717;
      font-size: 24px;
      font-weight: 500;
      letter-spacing: -.035em;
    }
    .meta-value::before { content: ""; display: inline-block; width: 24px; height: 24px; margin-right: 17px; vertical-align: -4px; border: 2px solid #111; }
    #kind::before { border-radius: 4px; }
    #destination::before { border-radius: 4px; box-shadow: inset 0 7px 0 -5px #fff; }
    .tag-row { display: flex; flex-wrap: wrap; gap: 10px; margin: 4px 0 18px; }
    .tag { padding: 7px 17px; border-radius: 999px; background: #f1f1f1; color: #747474; font-size: 16px; }
    .relation {
      display: flex;
      align-items: center;
      gap: 13px;
      padding: 0 0 24px;
      border-bottom: 2px dashed #dedede;
      color: #777;
      font-size: 19px;
      letter-spacing: -.02em;
    }
    .relation-icon { width: 24px; height: 24px; border: 2px solid #777; border-radius: 50%; }
    .next-action { margin: 16px 0 0; color: #777; font-size: 15px; }
    .actions {
      display: grid;
      grid-template-columns: repeat(3, minmax(0, 1fr));
      gap: 16px;
      padding-top: 30px;
      border-top: 0;
    }
    .btn {
      min-height: 116px;
      padding: 12px 18px;
      border-radius: 21px;
      font-size: 22px;
      font-weight: 400;
      letter-spacing: -.025em;
    }
    .btn-primary { color: #fff; background: #111; box-shadow: none; }
    .btn-ghost { color: #171717; background: #f4f4f4; }
    .btn-danger { color: var(--red); background: #fff5f5; }
    .feedback { min-height: 24px; margin: 18px 0 0; color: #777; font-size: 15px; text-align: center; }
    .footer-note { margin: 7px 0 0; color: #777; font-size: 19px; text-align: center; letter-spacing: -.025em; }
    .empty { padding: 80px 12px; }
    .empty-icon { display: none; }
    .empty h2 { margin: 0 0 7px; color: #171717; font-size: 30px; font-weight: 500; }
    .empty p { color: #777; font-size: 18px; }
    @media (max-width: 760px) {
      .shell { width: min(100% - 24px, 620px); padding-top: 18px; }
      .brand-wordmark { font-size: 22px; }
      .brand-context { font-size: 17px; }
      .main-card { margin-top: 28px; padding: 18px 22px 26px; border-radius: 29px; }
      .modal-kicker { font-size: 20px; }
      .idea-title { font-size: 36px; }
      .captured, .summary-label, .proposal-heading, .meta-label, .relation, .footer-note { font-size: 16px; }
      .summary { font-size: 20px; }
      .meta-value { font-size: 19px; }
      .meta:nth-child(2) { padding-left: 20px; }
      .meta-value::before { width: 19px; height: 19px; margin-right: 9px; }
      .actions { grid-template-columns: 1fr; gap: 10px; }
      .btn { min-height: 70px; }
    }
  </style>
  <style>
    /* Compact mode: same reference, reduced to roughly 60% for one-screen approval. */
    .shell { padding-top: 15px; padding-bottom: 28px; }
    .brand-wordmark { font-size: 20px; }
    .brand-context { font-size: 17px; }
    .main-card { margin-top: 24px; padding: 14px 32px 23px; border-radius: 27px; }
    .modal-handle { width: 42px; height: 4px; margin-bottom: 18px; }
    .modal-kicker { font-size: 16px; }
    .modal-tools { gap: 14px; }
    .modal-close { min-width: 22px; min-height: 22px; font-size: 23px; }
    .nav-button { min-width: 22px; min-height: 22px; font-size: 28px; }
    .idea-title { margin: 14px 0 5px; font-size: clamp(24px, 3vw, 29px); }
    .captured { font-size: 13px; }
    .summary-box { margin: 17px 0 16px; padding: 13px 19px 14px; border-radius: 13px; }
    .summary-label { font-size: 12px; }
    .summary { margin-top: 6px; font-size: 15px; }
    .proposal-heading { padding-top: 13px; font-size: 13px; }
    .meta-grid { margin: 10px 0 11px; }
    .meta { min-height: 45px; }
    .meta:nth-child(2) { padding-left: 36px; }
    .meta-label { font-size: 12px; }
    .meta-value { margin-top: 4px; font-size: 15px; }
    .meta-value::before { width: 15px; height: 15px; margin-right: 10px; border-width: 1.5px; }
    .tag-row { gap: 6px; margin: 2px 0 11px; }
    .tag { padding: 4px 10px; font-size: 10px; }
    .relation { gap: 8px; padding-bottom: 13px; font-size: 12px; }
    .relation-icon { width: 15px; height: 15px; border-width: 1.5px; }
    .next-action { margin-top: 9px; font-size: 10px; }
    .actions { gap: 9px; padding-top: 17px; }
    .btn { min-height: 68px; padding: 8px 12px; border-radius: 13px; font-size: 15px; }
    .feedback { min-height: 16px; margin-top: 10px; font-size: 10px; }
    .footer-note { margin-top: 4px; font-size: 12px; }
    .instruction-panel { margin-top: 14px; padding: 14px; border-radius: 13px; background: #f7f7f7; }
    .instruction-panel[hidden] { display: none; }
    .instruction-label { display: block; margin-bottom: 7px; color: #555; font-size: 12px; }
    .instruction-input {
      display: block;
      width: 100%;
      min-height: 72px;
      resize: vertical;
      padding: 10px 12px;
      border: 1px solid #d6d6d6;
      border-radius: 10px;
      outline: none;
      color: #171717;
      background: #fff;
      font: inherit;
      font-size: 13px;
    }
    .instruction-input:focus { border-color: #111; box-shadow: 0 0 0 2px rgba(0,0,0,.08); }
    .instruction-actions { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 8px; margin-top: 9px; }
    .instruction-action { min-width: 0; min-height: 34px; padding: 0 12px; border-radius: 9px; font-size: 12px; white-space: normal; overflow-wrap: anywhere; }
    .instruction-cancel { color: #555; background: #e9e9e9; }
    .instruction-apply { color: #fff; background: #111; }
    @media (max-width: 760px) {
      .shell { width: min(100% - 16px, 620px); padding-top: 10px; padding-bottom: 16px; }
      .brand-wordmark { font-size: 17px; }
      .brand-context { font-size: 14px; }
      .main-card { margin-top: 16px; padding: 11px 13px 15px; border-radius: 18px; }
      .modal-kicker { font-size: 14px; }
      .modal-tools { gap: 9px; }
      .modal-close { min-width: 19px; min-height: 19px; font-size: 20px; }
      .nav-button { min-width: 19px; min-height: 19px; font-size: 24px; }
      .idea-title { margin-top: 11px; font-size: 23px; }
      .captured, .summary-label, .proposal-heading, .meta-label, .relation, .footer-note { font-size: 11px; }
      .summary-box { margin-top: 14px; padding: 11px 15px 12px; }
      .summary { font-size: 14px; }
      .meta:nth-child(2) { padding-left: 15px; }
      .meta-value { font-size: 14px; }
      .meta-value::before { width: 14px; height: 14px; margin-right: 7px; }
      .tag { padding: 4px 9px; font-size: 10px; }
      .next-action { font-size: 9px; }
      .actions { gap: 7px; padding-top: 14px; }
      .btn { min-height: 58px; border-radius: 11px; font-size: 14px; }
      .instruction-panel { margin-top: 10px; padding: 10px; }
      .instruction-input { min-height: 58px; padding: 8px 10px; font-size: 12px; }
      .instruction-action { min-height: 30px; font-size: 11px; }
    }
  </style>
</head>
<body>
  <main class="shell">
    <header class="topbar">
      <div class="brand">
        <div class="brand-wordmark">banana navy</div>
        <div class="brand-context">Knowledge exchange</div>
      </div>
      <div class="status"><span class="status-dot"></span><span id="statusText">Agent local actif</span></div>
    </header>

    <section class="hero">
      <div>
        <div class="eyebrow">Inbox review · validation humaine</div>
        <h1>Une idée mérite mieux qu’un coin perdu.</h1>
        <p class="hero-copy">L’agent propose. Tu décides. Une validation transforme la capture brute en connaissance structurée.</p>
      </div>
    </section>

    <section class="layout">
      <article class="card main-card">
        <div id="review">
          <div class="modal-handle"></div>
          <div class="modal-topbar">
            <div class="modal-kicker" id="progress">Inbox · 1 sur 1</div>
            <div class="modal-tools">
              <button class="modal-close" id="closeButton" aria-label="Fermer">×</button>
              <button class="nav-button" id="previousButton" aria-label="Idée précédente" disabled>‹</button>
              <button class="nav-button" id="nextButton" aria-label="Idée suivante" disabled>›</button>
            </div>
          </div>
          <h2 class="idea-title" id="title">Chargement…</h2>
          <div class="captured" id="captured"></div>
          <div class="summary-box">
            <div class="summary-label">Note originale</div>
            <div class="summary" id="summary">Chargement…</div>
          </div>
          <div class="proposal-heading">Proposition de l’agent</div>
          <div class="meta-grid">
            <div class="meta"><div class="meta-label">Dossier</div><div class="meta-value" id="destination"></div></div>
            <div class="meta"><div class="meta-label">Type de note</div><div class="meta-value" id="kind"></div></div>
          </div>
          <div class="tag-row" id="tags"></div>
          <div class="relation"><span class="relation-icon" aria-hidden="true"></span><span id="relation">Relier à « Knowledge exchange »</span></div>
          <div class="next-action" id="nextAction"></div>
          <div class="actions">
            <button class="btn btn-primary" id="approveButton">Valider</button>
            <button class="btn btn-ghost" id="modifyButton">Modifier</button>
            <button class="btn btn-danger" id="rejectButton">Refuser</button>
          </div>
          <div class="instruction-panel" id="instructionPanel" hidden>
            <label class="instruction-label" for="instructionInput">Consignes pour l’agent</label>
            <textarea class="instruction-input" id="instructionInput" placeholder="Ex. Classe-la comme un projet B2B, rattache-la à l’engineering et propose un premier livrable concret."></textarea>
            <div class="instruction-actions">
              <button class="instruction-action instruction-cancel" id="cancelInstructionButton">Annuler</button>
              <button class="instruction-action instruction-apply" id="applyInstructionButton">Mettre à jour la proposition</button>
            </div>
          </div>
          <p class="feedback" id="feedback"></p>
          <p class="footer-note">La note sera classée après validation.</p>
        </div>
        <div class="empty" id="empty">
          <h2>Inbox à jour</h2>
          <p>Aucune idée n’attend ta validation.</p>
        </div>
      </article>

      <aside class="card side">
        <div class="side-title">Le geste de validation</div>
        <p class="side-copy">Tu n’as pas besoin de réécrire toute l’idée. Tu confirmes la direction, et le brain fait le reste.</p>
        <div class="steps">
          <div class="step"><div class="step-number">1</div><div><strong>Lire</strong><span>La capture originale reste visible.</span></div></div>
          <div class="step"><div class="step-number">2</div><div><strong>Décider</strong><span>Valider ou refuser la proposition.</span></div></div>
          <div class="step"><div class="step-number">3</div><div><strong>Structurer</strong><span>La note et le lien Inbox sont créés.</span></div></div>
        </div>
      </aside>
    </section>
  </main>
  <script>
    const $ = (id) => document.getElementById(id);
    const review = $("review");
    const empty = $("empty");
    const buttons = ["modifyButton", "rejectButton", "approveButton"].map($);

    function safe(value) {
      return String(value ?? "—");
    }

    function setBusy(busy, message) {
      buttons.forEach((button) => button.disabled = busy);
      if (message) $("feedback").textContent = message;
    }

    function kindLabel(kind) {
      return {
        topic: "Idée à explorer",
        question: "Question ouverte",
        experiment: "Expérience",
        decision: "Décision proposée",
        pattern: "Pattern",
        tool: "Outil",
        project: "Projet",
        task: "Action"
      }[kind] || "Idée à explorer";
    }

    function folderLabel(destination) {
      return safe(destination)
        .replace(/^\d+\s*-\s*/, "")
        .replace(/\s+ou une nouvelle note sujet/i, " / sujets")
        .replace(/\//g, " / ")
        .replace(/\s+/g, " ")
        .trim();
    }

    function capturedLabel(runDate) {
      if (!runDate) return "Capture en attente";
      const current = new Date().toISOString().slice(0, 10);
      if (runDate === current) return "Capturée aujourd’hui";
      return "Capturée le " + runDate;
    }

    function renderTags(tags) {
      const container = $("tags");
      container.replaceChildren();
      (Array.isArray(tags) ? tags : []).slice(0, 6).forEach((tag) => {
        const chip = document.createElement("span");
        chip.className = "tag";
        chip.textContent = "#" + safe(tag).replace(/\s+/g, "-");
        container.appendChild(chip);
      });
    }

    function render(data) {
      if (!data.pending) {
        review.style.display = "none";
        empty.style.display = "block";
        $("statusText").textContent = "En attente de nouvelles idées";
        return;
      }
      review.style.display = "block";
      empty.style.display = "none";
      $("statusText").textContent = "Une décision est attendue";
      const item = data.item;
      $("progress").textContent = "Inbox · " + data.position + " sur " + data.total;
      $("title").textContent = safe(item.title);
      $("captured").textContent = capturedLabel(data.run_date);
      $("summary").textContent = safe(item.source || item.summary);
      $("kind").textContent = kindLabel(item.kind);
      $("destination").textContent = folderLabel(item.destination);
      $("relation").textContent = "Relier à « " + safe(item.project || "Knowledge exchange") + " »";
      $("nextAction").textContent = "Prochaine étape : " + safe(item.next_action || "À clarifier") + " · Confiance " + Math.round(Number(item.confidence || 0) * 100) + " %";
      $("instructionInput").value = safe(item.user_instructions === undefined ? "" : item.user_instructions).replace(/^—$/, "");
      renderTags(item.tags);
      $("feedback").textContent = "";
    }

    async function refresh() {
      try {
        const response = await fetch("/api/pending", { cache: "no-store" });
        render(await response.json());
      } catch (error) {
        $("statusText").textContent = "Agent local indisponible";
        $("feedback").textContent = "Impossible de joindre le service local.";
      }
    }

    async function decision(value) {
      setBusy(true, value === "approve" ? "Création de la note structurée…" : "Retour dans l’Inbox…");
      try {
        const response = await fetch("/api/decision", {
          method: "POST",
          headers: {"Content-Type": "application/json"},
          body: JSON.stringify({decision: value})
        });
        const result = await response.json();
        if (!result.ok) throw new Error(result.error || "Décision refusée");
        await refresh();
      } catch (error) {
        setBusy(false, error.message);
      }
    }

    async function submitInstructions() {
      const instructions = $("instructionInput").value.trim();
      if (!instructions) {
        $("feedback").textContent = "Écris une consigne avant de mettre à jour la proposition.";
        return;
      }
      setBusy(true, "L’agent relit la capture avec ta consigne…");
      try {
        const response = await fetch("/api/instructions", {
          method: "POST",
          headers: {"Content-Type": "application/json"},
          body: JSON.stringify({instructions})
        });
        const result = await response.json();
        if (!result.ok) throw new Error(result.error || "La consigne n’a pas pu être appliquée");
        $("instructionPanel").hidden = true;
        await refresh();
        $("feedback").textContent = "Proposition mise à jour avec ta consigne.";
      } catch (error) {
        $("feedback").textContent = error.message;
      } finally {
        setBusy(false);
      }
    }

    $("approveButton").addEventListener("click", () => decision("approve"));
    $("rejectButton").addEventListener("click", () => decision("reject"));
    $("modifyButton").addEventListener("click", () => {
      const panel = $("instructionPanel");
      panel.hidden = !panel.hidden;
      if (!panel.hidden) $("instructionInput").focus();
    });
    $("cancelInstructionButton").addEventListener("click", () => {
      $("instructionPanel").hidden = true;
      $("feedback").textContent = "";
    });
    $("applyInstructionButton").addEventListener("click", submitInstructions);
    $("closeButton").addEventListener("click", () => window.close());
    refresh();
    setInterval(refresh, 3000);
  </script>
</body>
</html>"""


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--vault", default=os.getenv("OBSIDIAN_VAULT_PATH", DEFAULT_VAULT))
    parser.add_argument("--server", action="store_true", help="Run the local approval web panel")
    parser.add_argument("--demo", action="store_true", help="Run a no-write demo panel")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    return parser.parse_args()


def now_date() -> str:
    return dt.datetime.now().astimezone().date().isoformat()


def obsidian_url(vault_name: str, relative_file: str) -> str:
    return (
        "obsidian://open?vault="
        + urllib.parse.quote(vault_name, safe="")
        + "&file="
        + urllib.parse.quote(relative_file.removesuffix(".md"), safe="")
    )


def safe_slug(value: str) -> str:
    value = value.strip().replace("/", "-")
    value = re.sub(r"\s+", " ", value)
    value = re.sub(r"[^\w .-]", "", value, flags=re.UNICODE)
    value = value.strip(" .-") or "Capture"
    return value[:90]


def destination_for(kind: str) -> str:
    return {
        "project": "03 - Projects",
        "experiment": "06 - Experiments",
        "decision": "05 - Decisions",
        "tool": "02 - Tools",
        "pattern": "04 - Exchange",
        "question": "04 - Exchange",
        "topic": "01 - Spheres",
        "task": "03 - Projects",
    }.get(kind, "04 - Exchange")


def note_title(item: dict[str, Any]) -> str:
    return str(item.get("title") or "Capture à clarifier").strip()


def render_note(item: dict[str, Any], run_date: str, approver: str) -> str:
    title = note_title(item)
    tags = " ".join("#" + str(tag).replace(" ", "-") for tag in item.get("tags", []))
    try:
        confidence = float(item.get("confidence", 0.0))
    except (TypeError, ValueError):
        confidence = 0.0
    return f'''---
type: {item.get("kind", "topic")}
status: proposed
created: {run_date}
validated_by: {approver}
source: "[[Inbox]]"
---

# {title}

## Résumé

{item.get("summary") or item.get("source")}

## Capture originale

> {item.get("source")}

## Contexte

- **Sphère :** {item.get("sphere") or "À clarifier"}
- **Projet :** {item.get("project") or "Banana Navy"}
- **Outil :** {item.get("tool") or "—"}
- **Destination proposée par l’agent :** {item.get("destination") or "À clarifier"}
- **Confiance initiale :** {confidence:.0%}

## Prochaine action

{item.get("next_action") or "À clarifier"}

## Validation

- [x] Proposition revue dans le panneau Banana Navy
- [x] Acceptée le {run_date}
- **Validée par :** {approver}

## Tags

{tags or "#à-clarifier"}
'''


def create_note(vault: Path, item: dict[str, Any], run_date: str) -> tuple[Path, str]:
    folder = vault / destination_for(str(item.get("kind", "topic")))
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{safe_slug(note_title(item))}.md"
    if not path.exists():
        path.write_text(render_note(item, run_date, "Svetlana"), encoding="utf-8")
    return path, path.relative_to(vault).as_posix()


def update_inbox(inbox_path: Path, source: str, relative_note: str, run_date: str) -> None:
    markdown = inbox_path.read_text(encoding="utf-8")
    start_marker = "<!-- TRIAGE_INPUT_START -->"
    end_marker = "<!-- TRIAGE_INPUT_END -->"
    start = markdown.find(start_marker)
    end = markdown.find(end_marker, start + len(start_marker))
    if start < 0 or end < 0:
        raise RuntimeError("Inbox capture markers not found")
    before = markdown[: start + len(start_marker)]
    block = markdown[start + len(start_marker) : end]
    after = markdown[end:]
    link_name = relative_note.removesuffix(".md")
    replacement = f"- [x] [[{link_name}]] — validée par panneau le {run_date}"
    pattern = re.compile(r"(?m)^\s*(?:>\s*)?(?:-\s*)?" + re.escape(source.strip()) + r"\s*$")
    if pattern.search(block):
        block = pattern.sub(replacement, block, count=1)
    else:
        block = block.rstrip() + "\n" + replacement + "\n"
    inbox_path.write_text(before + block + after, encoding="utf-8")


def append_rejection(report_path: Path, item: dict[str, Any], run_date: str) -> None:
    with report_path.open("a", encoding="utf-8") as handle:
        handle.write(
            f"\n## ❌ Refusée — {item.get('title', 'Capture')}\n\n"
            f"- Capture : {item.get('source', '')}\n"
            f"- Décision : refusée via panneau local le {run_date}\n"
        )


def refine_item_with_instructions(item: dict[str, Any], instructions: str) -> tuple[dict[str, Any], str]:
    """Ask the local agent to revisit one proposal with human guidance."""
    source = str(item.get("source", "")).strip()
    current = {
        "title": item.get("title", ""),
        "kind": item.get("kind", ""),
        "summary": item.get("summary", ""),
        "sphere": item.get("sphere", ""),
        "project": item.get("project", ""),
        "tool": item.get("tool", ""),
        "destination": item.get("destination", ""),
        "next_action": item.get("next_action", ""),
        "tags": item.get("tags", []),
    }
    guided_capture = (
        f"Capture originale : {source}\n"
        f"Proposition actuelle : {json.dumps(current, ensure_ascii=False)}\n"
        f"Consigne de l'utilisateur : {instructions}\n\n"
        "Réévalue la proposition en respectant cette consigne. Conserve la capture originale "
        "comme source et retourne une proposition directement exploitable."
    )
    items, agent = call_ollama(
        os.getenv("OLLAMA_URL", DEFAULT_OLLAMA_URL),
        os.getenv("OLLAMA_MODEL", DEFAULT_OLLAMA_MODEL),
        [guided_capture],
        now_date(),
    )
    if not items:
        raise RuntimeError("L’agent n’a retourné aucune proposition")
    if agent != "ollama":
        updated = dict(item)
        updated["user_instructions"] = instructions
        return updated, agent
    refined = dict(items[0])
    refined["source"] = source
    refined["user_instructions"] = instructions
    return refined, agent


def write_decision_state(pending: dict[str, Any], item: dict[str, Any], decision: str, note: str = "") -> None:
    state_path = Path(pending["state_path"])
    state = load_state(state_path)
    processed = state.setdefault("processed", {})
    processed[source_id(str(item.get("source", "")))] = {
        "source": item.get("source", ""),
        "date": pending["run_date"],
        "decision": decision,
        "note": note,
    }
    state_path.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


class ApprovalApp:
    def __init__(self, vault: Path, pending_path: Path, demo: bool = False) -> None:
        self.vault = vault
        self.pending_path = pending_path
        self.demo = demo
        self.lock = threading.Lock()
        self.demo_decision: str | None = None
        self.demo_item = {
            "source": "Créer un agent qui résume les notes de réunion",
            "title": "Agent de synthèse des réunions",
            "kind": "experiment",
            "summary": "Tester un agent local capable de transformer une note de réunion en décisions et prochaines actions.",
            "sphere": "AI & agents",
            "project": "Knowledge exchange system",
            "tool": "Ollama + Obsidian",
            "destination": "06 - Experiments/Experiment registry.md",
            "next_action": "Choisir une note de réunion test",
            "confidence": 0.86,
            "tags": ["réunions", "agent", "knowledge-exchange"],
        }

    def read_pending(self) -> dict[str, Any]:
        if self.demo:
            if self.demo_decision:
                return {"pending": False, "demo_decision": self.demo_decision}
            return {"pending": True, "position": 1, "total": 1, "item": self.demo_item, "demo": True}
        if not self.pending_path.exists():
            return {"pending": False}
        try:
            payload = json.loads(self.pending_path.read_text(encoding="utf-8"))
            items = payload.get("items", [])
            if not items:
                return {"pending": False}
            return {
                "pending": True,
                "position": 1,
                "total": len(items),
                "item": items[0],
                "run_date": payload.get("run_date"),
            }
        except (OSError, json.JSONDecodeError, TypeError):
            return {"pending": False, "error": "pending file unreadable"}

    def open_report(self) -> None:
        if self.demo:
            subprocess.Popen(["/usr/bin/open", "obsidian://open?vault=Obsidian%20Vault&file=07%20-%20Inbox%2FInbox"])
            return
        if not self.pending_path.exists():
            return
        payload = json.loads(self.pending_path.read_text(encoding="utf-8"))
        report_path = Path(payload["report_path"])
        relative = report_path.relative_to(self.vault).as_posix()
        subprocess.Popen(["/usr/bin/open", obsidian_url(self.vault.name, relative)])

    def apply_decision(self, decision: str) -> dict[str, Any]:
        if decision not in {"approve", "reject"}:
            return {"ok": False, "error": "decision must be approve or reject"}
        with self.lock:
            if self.demo:
                self.demo_decision = decision
                return {"ok": True, "decision": decision, "demo": True}
            if not self.pending_path.exists():
                return {"ok": False, "error": "no approval pending"}
            try:
                pending = json.loads(self.pending_path.read_text(encoding="utf-8"))
                items = pending.get("items", [])
                if not items:
                    self.pending_path.unlink(missing_ok=True)
                    return {"ok": False, "error": "no item pending"}
                item = items.pop(0)
                run_date = str(pending.get("run_date") or now_date())
                if decision == "approve":
                    note_path, note_relative = create_note(self.vault, item, run_date)
                    update_inbox(Path(pending["inbox_path"]), str(item.get("source", "")), note_relative, run_date)
                    write_decision_state(pending, item, "approved", note_relative)
                    result = {"ok": True, "decision": decision, "note": str(note_path)}
                else:
                    append_rejection(Path(pending["report_path"]), item, run_date)
                    write_decision_state(pending, item, "rejected")
                    result = {"ok": True, "decision": decision}
                if items:
                    pending["items"] = items
                    self.pending_path.write_text(json.dumps(pending, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
                else:
                    self.pending_path.unlink(missing_ok=True)
                return result
            except (OSError, KeyError, json.JSONDecodeError, RuntimeError, TypeError) as exc:
                return {"ok": False, "error": str(exc)}

    def apply_instructions(self, instructions: str) -> dict[str, Any]:
        instructions = re.sub(r"\s+", " ", instructions).strip()
        if not instructions:
            return {"ok": False, "error": "instructions cannot be empty"}
        if len(instructions) > 2000:
            return {"ok": False, "error": "instructions are limited to 2000 characters"}
        with self.lock:
            if self.demo:
                self.demo_item["user_instructions"] = instructions
                return {"ok": True, "demo": True, "agent": "demo", "item": self.demo_item}
            if not self.pending_path.exists():
                return {"ok": False, "error": "no approval pending"}
            try:
                pending = json.loads(self.pending_path.read_text(encoding="utf-8"))
                items = pending.get("items", [])
                if not items:
                    return {"ok": False, "error": "no item pending"}
                refined, agent = refine_item_with_instructions(items[0], instructions)
                items[0] = refined
                pending["items"] = items
                pending["last_instruction"] = instructions
                pending["updated_at"] = dt.datetime.now().astimezone().isoformat(timespec="seconds")
                self.pending_path.write_text(json.dumps(pending, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
                report_path = Path(pending["report_path"])
                report_path.write_text(
                    render_report(
                        str(pending.get("run_date") or now_date()),
                        Path(pending["inbox_path"]),
                        items,
                        "ollama-guided" if agent == "ollama" else "fallback-guided",
                        0,
                    ),
                    encoding="utf-8",
                )
                return {"ok": True, "agent": agent, "item": refined}
            except (OSError, KeyError, json.JSONDecodeError, RuntimeError, TypeError, ValueError) as exc:
                return {"ok": False, "error": str(exc)}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args: Any) -> None:
        return

    @property
    def app(self) -> ApprovalApp:
        return self.server.app  # type: ignore[attr-defined]

    def send_json(self, payload: dict[str, Any], status: int = 200) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        if self.path.startswith("/api/pending"):
            self.send_json(self.app.read_pending())
            return
        if self.path.startswith("/api/health"):
            self.send_json({"ok": True, "service": "banana-navy-approval-panel"})
            return
        body = HTML_PAGE.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self) -> None:
        length = int(self.headers.get("Content-Length", "0"))
        payload = json.loads(self.rfile.read(length).decode("utf-8") or "{}")
        if self.path.startswith("/api/decision"):
            result = self.app.apply_decision(str(payload.get("decision", "")))
            self.send_json(result, 200 if result.get("ok") else 400)
            return
        if self.path.startswith("/api/instructions"):
            result = self.app.apply_instructions(str(payload.get("instructions", "")))
            self.send_json(result, 200 if result.get("ok") else 400)
            return
        if self.path.startswith("/api/open"):
            self.app.open_report()
            self.send_json({"ok": True})
            return
        self.send_json({"ok": False, "error": "not found"}, 404)


def open_panel(port: int) -> None:
    subprocess.Popen(["/usr/bin/open", f"http://127.0.0.1:{port}/"])


def watch_pending(app: ApprovalApp, port: int) -> None:
    last_signature: tuple[int, int] | None = None
    while True:
        try:
            stat = app.pending_path.stat()
            signature = (stat.st_mtime_ns, stat.st_size)
            if signature != last_signature:
                last_signature = signature
                open_panel(port)
        except FileNotFoundError:
            last_signature = None
        time.sleep(2)


def run_server(vault: Path, port: int, demo: bool) -> int:
    pending_path = vault / "07 - Inbox" / ".triage-pending.json"
    app = ApprovalApp(vault, pending_path, demo=demo)
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    server.app = app  # type: ignore[attr-defined]
    if not demo:
        threading.Thread(target=watch_pending, args=(app, port), daemon=True).start()
    open_panel(port)
    print(f"Approval panel running at http://127.0.0.1:{port}/", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


def main() -> int:
    args = parse_args()
    vault = Path(args.vault).expanduser().resolve()
    return run_server(vault, args.port, demo=args.demo)


if __name__ == "__main__":
    raise SystemExit(main())
