"use strict";

const fs = require("fs");
const path = require("path");

const HERE = __dirname;
const BUNDLE = process.env.STUDIO_BUNDLE || "C:\\Program Files\\TikTok LIVE Studio\\1.41.2\\resources\\app\\electron\\main-bundle.js";
const LOGIN = process.env.APPDATA + "\\TikTok LIVE Studio\\TTStore\\login.json";
const OUT = path.join(HERE, "tiktok_session.txt");

function fail(message) {
  process.stdout.write("fail " + message + "\n");
  process.exit(0);
}

function bytesOf(text) {
  const out = new Uint8Array(text.length);
  for (let i = 0; i < text.length; i++) out[i] = text.charCodeAt(i) & 255;
  return out;
}

function loadWasm() {
  const source = fs.readFileSync(BUNDLE, "utf8");
  const start = source.indexOf("AGFzbQ");
  const end = source.indexOf('"', start);
  if (start < 0 || end < 0) fail("cipher module missing");
  return Buffer.from(source.slice(start, end), "base64");
}

function decryptAll(cookies) {
  const binary = loadWasm();
  let memory = null;
  const imports = {
    a: {
      a: function (needed) {
        try {
          if (!memory) return 0;
          const want = needed >>> 0;
          const have = memory.buffer.byteLength;
          if (want <= have) return 1;
          const pages = ((want - have + 65535) >>> 16) + 1;
          memory.grow(pages);
          return 1;
        } catch (err) {
          return 0;
        }
      },
      b: function () {
        return Date.now();
      },
      c: function (dest, src, len) {
        new Uint8Array(memory.buffer).copyWithin(dest, src, src + len);
      }
    }
  };
  const instance = new WebAssembly.Instance(new WebAssembly.Module(binary), imports);
  memory = instance.exports.d;
  if (instance.exports.e) instance.exports.e();
  const malloc = instance.exports.f;
  const decrypt = instance.exports.j;

  function put(data) {
    const ptr = malloc(data.length || 1);
    new Uint8Array(memory.buffer).set(data, ptr);
    return ptr;
  }

  function one(value, key) {
    const cipher = bytesOf(value);
    const keyBytes = bytesOf(key);
    const cipherPtr = put(cipher);
    const keyPtr = put(keyBytes);
    const lenPtr = malloc(4);
    decrypt(cipherPtr, cipher.length, 0, lenPtr, 3, keyPtr);
    const heap = new Uint8Array(memory.buffer);
    const size = new DataView(heap.buffer).getInt32(lenPtr, true);
    if (!size || size < 0 || size > 4096) return "";
    const outPtr = malloc(size);
    decrypt(cipherPtr, cipher.length, outPtr, lenPtr, 3, keyPtr);
    const written = new DataView(memory.buffer).getInt32(lenPtr, true);
    if (!written || written < 0 || written > 4096) return "";
    return Buffer.from(new Uint8Array(memory.buffer).slice(outPtr, outPtr + written)).toString("utf8");
  }

  const found = {};
  for (const cookie of cookies) {
    if (!cookie || !cookie.name || !cookie.value || !cookie.encKey) continue;
    try {
      found[cookie.name] = one(cookie.value, cookie.encKey);
    } catch (err) {
      found[cookie.name] = "";
    }
  }
  return found;
}

function main() {
  if (!fs.existsSync(LOGIN)) fail("studio login file missing");
  const data = JSON.parse(fs.readFileSync(LOGIN, "utf8"));
  const cookies = data.cookies || [];
  let decoded;
  try {
    decoded = decryptAll(cookies);
  } catch (err) {
    fail(String(err && err.message ? err.message : err).slice(0, 180));
  }
  const country = decoded["store-country-code"] || "";
  const idc = decoded["tt-target-idc"] || "";
  const sid = decoded.sessionid || decoded.sessionid_ss || decoded.sid_tt || "";
  const countryOk = /^[a-z]{2}$/i.test(country);
  const idcOk = /^[a-z0-9-]{2,24}$/i.test(idc);
  const sidOk = /^[0-9a-f]{32}$/i.test(sid);
  process.stdout.write("country " + (countryOk ? "1" : "0") + "\n");
  process.stdout.write("idc " + (idcOk ? "1" : "0") + "\n");
  process.stdout.write("sid " + (sidOk ? "1" : "0") + "\n");
  if (!sidOk) {
    process.stdout.write("wrote 0\n");
    return;
  }
  const lines = [
    "# Saved from this PC by TikTok GTA. Leave this file here.",
    "sessionid=" + sid
  ];
  if (idcOk) lines.push("tt-target-idc=" + idc);
  fs.writeFileSync(OUT, lines.join("\n") + "\n", "utf8");
  process.stdout.write("wrote 1\n");
}

main();
