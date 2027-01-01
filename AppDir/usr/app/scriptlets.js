// Copyright © 2026 Randall Coulter — GPL-3.0
// Limited uBlock-style scriptlet engine for Aevora.
// Rules are supplied as [domains, excludedDomains, name, args] arrays.
// Unsupported scriptlets are ignored safely. Each handler is guarded.
function AevoraScriptlets(rules) {
  try {
    if (!Array.isArray(rules) || !rules.length) return;
    var host = (location.hostname || '').toLowerCase().replace(/\.$/, '');
    if (!host) return;

    function domainMatch(pattern, name) {
      if (pattern === '*') return true;
      if (pattern.slice(-2) === '.*') {
        return name.indexOf(pattern.slice(0, -1)) === 0;
      }
      if (pattern.indexOf('*') !== -1) {
        var parts = pattern.split('*');
        return name.indexOf(parts[0]) === 0 && name.slice(-parts[1].length) === parts[1];
      }
      return name === pattern || name.slice(-(pattern.length + 1)) === '.' + pattern;
    }
    function hostMatch(list) {
      for (var i = 0; i < list.length; i++) {
        if (domainMatch(list[i], host)) return true;
      }
      return false;
    }
    function toRegex(value) {
      try {
        if (value.length > 1 && value[0] === '/' && value.lastIndexOf('/') > 0) {
          var end = value.lastIndexOf('/');
          return new RegExp(value.slice(1, end), value.slice(end + 1));
        }
        return new RegExp(value);
      } catch (e) { return null; }
    }
    function valueOf(raw) {
      if (raw === 'true') return true;
      if (raw === 'false') return false;
      if (raw === 'null') return null;
      if (raw === 'undefined') return undefined;
      if (raw === 'noopFunc') return function () {};
      if (raw === 'trueFunc') return function () { return true; };
      if (raw === 'falseFunc') return function () { return false; };
      if (raw === 'emptyStr') return '';
      if (raw === 'emptyArr') return [];
      if (raw === 'emptyObj') return {};
      if (/^-?\d+(\.\d+)?$/.test(raw)) return Number(raw);
      return raw;
    }
    function target(path) {
      var parts = String(path || '').split('.');
      if (!parts.length || !parts[0]) return null;
      var root = parts.shift();
      var obj;
      try { obj = window[root]; } catch (e) { return null; }
      if (obj === undefined) return null;
      while (parts.length > 1) {
        var next = parts.shift();
        try { obj = obj[next]; } catch (e) { return null; }
        if (obj === undefined || obj === null) return null;
      }
      if (!parts.length) return null;
      return { owner: obj, key: parts[0] };
    }
    function describe(obj, key, value, constant) {
      Object.defineProperty(obj, key, {
        get: function () { return value; },
        set: constant ? function () {} : undefined,
        configurable: false
      });
    }
    function defineProperty(path, value, constant) {
      var t = target(path);
      if (!t) return;
      try {
        describe(t.owner, t.key, value, constant);
        return;
      } catch (e) {}
      // Some host objects (for example navigator) reject own properties.
      // Define the same property on the nearest prototype instead.
      try {
        var proto = Object.getPrototypeOf(t.owner);
        while (proto) {
          try { describe(proto, t.key, value, constant); return; } catch (e) {}
          proto = Object.getPrototypeOf(proto);
        }
      } catch (e) {}
      try {
        if (!constant) t.owner[t.key] = value;
      } catch (ignored) {}
    }
    function removeNodes(selector, pattern) {
      var regex = pattern ? toRegex(pattern) : null;
      function clean(root) {
        try {
          var nodes = root.querySelectorAll ? root.querySelectorAll(selector || '*') : [];
          for (var i = 0; i < nodes.length; i++) {
            var node = nodes[i];
            if (!node || !node.parentNode) continue;
            if (node.tagName === 'HTML' || node.tagName === 'BODY') continue;
            var text = node.textContent || '';
            if (selector && node.matches && !node.matches(selector)) continue;
            if (pattern && !(regex ? regex.test(text) : text.indexOf(pattern) !== -1)) continue;
            // The remove-node-text scriptlet removes element text nodes and
            // matching inline scripts, never whole page containers.
            if (node.tagName === 'SCRIPT' || node.childNodes.length === 1) {
              node.parentNode.removeChild(node);
            } else if (node.childNodes) {
              for (var j = node.childNodes.length - 1; j >= 0; j--) {
                var child = node.childNodes[j];
                if (child.nodeType === 3) {
                  var t = child.textContent || '';
                  if (!pattern || (regex ? regex.test(t) : t.indexOf(pattern) !== -1)) {
                    node.removeChild(child);
                  }
                }
              }
            }
          }
        } catch (e) {}
      }
      clean(document);
      try {
        var observer = new MutationObserver(function () { clean(document); });
        var started = false;
        var start = function () {
          clean(document);
          if (started || !document.documentElement) return;
          started = true;
          observer.observe(document.documentElement, { childList: true, subtree: true });
        };
        start();
        document.addEventListener('DOMContentLoaded', start, { once: true });
      } catch (e) {}
    }
    function wrapFetch(pattern) {
      var regex = toRegex(pattern);
      if (!regex || typeof window.fetch !== 'function') return;
      var original = window.fetch;
      window.fetch = function (input, init) {
        var url = typeof input === 'string' ? input : (input && input.url) || '';
        if (regex.test(url)) return Promise.reject(new TypeError('Blocked by Aevora'));
        return original.apply(this, arguments);
      };
    }
    function wrapXhr(pattern) {
      var regex = toRegex(pattern);
      if (!regex || typeof XMLHttpRequest === 'undefined') return;
      var open = XMLHttpRequest.prototype.open;
      var send = XMLHttpRequest.prototype.send;
      XMLHttpRequest.prototype.open = function (method, url) {
        this.__aevoraBlocked = regex.test(String(url || ''));
        return open.apply(this, arguments);
      };
      XMLHttpRequest.prototype.send = function () {
        if (this.__aevoraBlocked) {
          try {
            this.dispatchEvent(new Event('error'));
            if (typeof this.onerror === 'function') this.onerror(new Event('error'));
          } catch (e) {}
          return;
        }
        return send.apply(this, arguments);
      };
    }
    function wrapListener(pattern) {
      var regex = toRegex(pattern);
      if (!regex || typeof EventTarget === 'undefined') return;
      var add = EventTarget.prototype.addEventListener;
      EventTarget.prototype.addEventListener = function (type, listener, options) {
        if (regex.test(String(type))) return;
        return add.apply(this, arguments);
      };
    }

    for (var i = 0; i < rules.length; i++) {
      var rule = rules[i];
      if (!Array.isArray(rule) || rule.length < 3) continue;
      var domains = rule[0] || [];
      var excluded = rule[1] || [];
      if (!hostMatch(domains) || (excluded.length && hostMatch(excluded))) continue;
      var name = String(rule[2] || '');
      var args = rule[3] || [];
      try {
        if (name === 'set' || name === 'set-constant' || name === 'setConstant') {
          if (args.length >= 2) defineProperty(args[0], valueOf(args[1]), name !== 'set');
        } else if (name === 'set-local-storage-item' || name === 'setLocalStorageItem') {
          if (args.length >= 2) {
            try {
              if (args[1] === '$remove$') localStorage.removeItem(args[0]);
              else localStorage.setItem(args[0], String(valueOf(args[1])));
            } catch (e) {}
          }
        } else if (name === 'cookie-remover' || name === 'cookieRemover') {
          if (args.length) {
            var removeRegex = toRegex(args[0]);
            if (removeRegex) {
              document.cookie.split(';').forEach(function (part) {
                var namePart = part.split('=')[0].trim();
                if (namePart && removeRegex.test(namePart)) {
                  document.cookie = namePart + '=; expires=Thu, 01 Jan 1970 00:00:00 GMT; path=/';
                }
              });
            }
          }
        } else if (name === 'set-cookie' || name === 'setCookie' || name === 'set-cookie-reload') {
          if (args.length >= 2) {
            try {
              var cookie = args[0] + '=' + args[1];
              if (!/;\s*path=/i.test(cookie)) cookie += '; path=/';
              if (!/;\s*SameSite=/i.test(cookie)) cookie += '; SameSite=Lax';
              if (location.protocol === 'https:') cookie += '; Secure';
              document.cookie = cookie;
            } catch (e) {}
          }
        } else if (name === 'rmnt' || name === 'remove-node-text') {
          if (args.length >= 2) removeNodes(args[0], args[1]);
        } else if (name === 'no-fetch-if' || name === 'noFetchIf') {
          if (args.length) wrapFetch(args[0]);
        } else if (name === 'no-xhr-if' || name === 'noXhrIf') {
          if (args.length) wrapXhr(args[0]);
        } else if (name === 'aeld' || name === 'addEventListener-defuser') {
          if (args.length) wrapListener(args[0]);
        }
        // Other advanced scriptlets (abort-current-inline-script, aost, aopw,
        // json-edit, no-setTimeout-if) are intentionally ignored when their
        // exact runtime semantics are unavailable; ignoring them avoids site
        // breakage while network and cosmetic blocks still apply.
      } catch (e) {}
    }
  } catch (e) {}
}
