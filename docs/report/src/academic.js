// Academic edition: number figures and tables per chapter, resolve cross-references, build the
// table of contents and the lists of figures and tables, and apply French spacing rules.
// Page numbers come from academic-pages.js, written by tools/build_pdf_academique.py after a first
// rendering. In that first rendering (ACAD_PASS1) every numbered element carries an invisible
// marker "@@id@@" that the build script finds again with pdftotext.
(function () {
  "use strict";
  var pages = window.TOC_PAGES || {};
  var pass1 = !!window.ACAD_PASS1;
  var EN = (document.documentElement.lang || "fr").slice(0, 2) === "en";
  var TABLE = EN ? "Table " : "Tableau ";
  var numberOf = {};   // id -> displayed number ("3", "3.2", "C", "4.1" for a figure...)
  var figures = [];    // {id, no, text}
  var tables = [];

  function txt(el) { return (el.textContent || "").replace(/\s+/g, " ").trim(); }

  function captionText(cap) {
    // caption without its source note, first sentence only (for the lists)
    var c = cap.cloneNode(true);
    c.querySelectorAll(".src, .where, .lbl, .mk, .st").forEach(function (n) { n.remove(); });
    var t = txt(c).replace(/\s+([,.;:])/g, "$1").replace(/\(\s*\)/g, "").replace(/^[\s.;:,]+/, "");
    var m = t.match(/^(.+?[.!?])(\s|$)/);
    t = m ? m[1] : t;
    return t.replace(/[.\s]+$/, "");
  }

  // ---- 1. walk the body in order: chapters, sections, figures, tables
  var chapNo = "", secNo = "", annex = false, fig = 0, tab = 0;
  var walker = document.querySelectorAll("h2.chapter[id], h3[id], h4[id], figure[id], table.data[id]");
  walker.forEach(function (el) {
    var tag = el.tagName;
    if (tag === "H2") {
      annex = el.classList.contains("annex");
      var num = el.querySelector(".num");
      chapNo = el.classList.contains("unnumbered") ? "" : txt(num);
      numberOf[el.id] = chapNo;
      secNo = ""; fig = 0; tab = 0;
    } else if (tag === "H3") {
      var no = el.querySelector(".no");
      secNo = no ? txt(no) : "";
      numberOf[el.id] = secNo;
      if (annex) { fig = 0; tab = 0; }
    } else if (tag === "H4") {
      numberOf[el.id] = secNo;
    } else if (tag === "FIGURE") {
      fig += 1;
      var n = (annex ? secNo : chapNo) + "." + fig;
      numberOf[el.id] = n;
      var cap = el.querySelector(":scope > figcaption");
      if (cap) {
        figures.push({ id: el.id, no: n, text: el.dataset.lof || captionText(cap) });
        var lbl = document.createElement("span");
        lbl.className = "lbl";
        lbl.textContent = "Figure " + n + " – ";
        cap.insertBefore(lbl, cap.firstChild);
      }
    } else if (tag === "TABLE") {
      tab += 1;
      var t = (annex ? secNo : chapNo) + "." + tab;
      numberOf[el.id] = t;
      var tc = el.querySelector("caption");
      if (tc) {
        tables.push({ id: el.id, no: t, text: el.dataset.lof || captionText(tc) });
        var tl = document.createElement("span");
        tl.className = "lbl";
        tl.textContent = TABLE + t + " – ";
        tc.insertBefore(tl, tc.firstChild);
      }
    }
  });

  // ---- 2. cross-references
  document.querySelectorAll("a.ref").forEach(function (a) {
    var id = (a.getAttribute("href") || "").replace(/^#/, "");
    a.textContent = numberOf[id] !== undefined && numberOf[id] !== "" ? numberOf[id] : "??";
  });

  // ---- 3. table of contents and lists
  function entry(list, cls, no, label, id) {
    var li = document.createElement("li");
    li.className = cls;
    var lab = document.createElement("span");
    lab.className = "lab";
    if (no) {
      var s = document.createElement("span");
      s.className = "no";
      s.textContent = no;
      lab.appendChild(s);
    }
    var t = document.createElement("span");
    t.className = "t";
    t.textContent = label;
    lab.appendChild(t);
    var dots = document.createElement("span");
    dots.className = "dots";
    var pg = document.createElement("span");
    pg.className = "pg";
    pg.textContent = pages[id] || "";
    li.append(lab, dots, pg);
    list.appendChild(li);
  }

  var toc = document.getElementById("toc");
  document.querySelectorAll("h2.chapter[id], h3[id]").forEach(function (h) {
    if (h.tagName === "H2") {
      var c = h.cloneNode(true);
      var nm = c.querySelector(".num");
      if (nm) nm.remove();
      var no = h.classList.contains("unnumbered") ? "" : numberOf[h.id];
      entry(toc, "l2", no, txt(c), h.id);
    } else {
      var c3 = h.cloneNode(true);
      var n3 = c3.querySelector(".no");
      if (n3) n3.remove();
      entry(toc, "l3", numberOf[h.id], txt(c3), h.id);
    }
  });
  var lof = document.getElementById("lof");
  figures.forEach(function (f) { entry(lof, "", "Figure " + f.no, f.text, f.id); });
  var lot = document.getElementById("lot");
  tables.forEach(function (t) { entry(lot, "", TABLE + t.no, t.text, t.id); });

  // ---- 4. French spacing: non-breaking spaces before high punctuation, inside guillemets,
  //         between a number and its unit, and as thousands separator. In the English edition
  //         only the apostrophes and the number-unit spaces are handled, except in French blocks.
  var NB = " ", NNB = " ";
  var units = "(ms|s|h|min|mA|mAh|Mo|Go|Ko|kHz|MHz|Hz|mm|dB|m|W|V|%|px|kΩ|Ω|nF|octets|jours|bits|tours|essais|questions|réponses|phrases|KB|MB|GB|bytes|days|turns|tries|answers|sentences|frames)";
  var reUnit = new RegExp("(\\d) " + units + "(?=[\\s,.;:)/·]|$)", "g");
  var tw = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT, {
    acceptNode: function (n) {
      var p = n.parentNode;
      if (!p) return NodeFilter.FILTER_REJECT;
      if (p.closest("code, script, style")) return NodeFilter.FILTER_REJECT;
      return NodeFilter.FILTER_ACCEPT;
    }
  });
  var nodes = [];
  while (tw.nextNode()) nodes.push(tw.currentNode);
  nodes.forEach(function (n) {
    var s = n.nodeValue;
    var o = s;
    var host = n.parentNode.closest("[lang]");
    var french = (host ? host.getAttribute("lang") : "fr").slice(0, 2) === "fr";
    if (!french) {
      s = s.replace(/([A-Za-z])'([A-Za-z])/g, "$1’$2");
      s = s.replace(reUnit, "$1" + NB + "$2");
      if (s !== o) n.nodeValue = s;
      return;
    }
    s = s.replace(/([A-Za-zÀ-ÿ])'([A-Za-zÀ-ÿ])/g, "$1’$2");
    s = s.replace(/([A-Za-zÀ-ÿ])'([A-Za-zÀ-ÿ])/g, "$1’$2");
    s = s.replace(/« /g, "«" + NB).replace(/ »/g, NB + "»");
    s = s.replace(/ ([:;!?])/g, NNB + "$1");
    s = s.replace(/(\d) (\d{3})(?!\d)/g, "$1" + NNB + "$2");
    s = s.replace(reUnit, "$1" + NB + "$2");
    s = s.replace(/(n°|§|≈|×|p\.) /g, "$1" + NB);
    s = s.replace(/ (–) /g, NB + "$1 ");
    if (s !== o) n.nodeValue = s;
  });

  // ---- 5. first rendering only: invisible markers read back by the build script
  if (pass1) {
    document.querySelectorAll("h2.chapter[id], h3[id], figure[id], table.data[id]").forEach(function (el) {
      if (el.tagName === "FIGURE" && !el.querySelector(":scope > figcaption")) return;
      var host = el.tagName === "TABLE" ? el.querySelector("caption") : el.tagName === "FIGURE" ? el.querySelector(":scope > figcaption") : el;
      if (!host) return;
      var mk = document.createElement("span");
      mk.className = "mk";
      mk.textContent = "@@" + el.id + "@@";
      host.insertBefore(mk, host.firstChild);
    });
  }
})();
