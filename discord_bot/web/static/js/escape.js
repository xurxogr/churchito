// Shared HTML escaping for every inline script that builds markup from
// Discord-provided strings (role, channel and emoji names, user text).
//
// Escapes the five characters that matter in both text and attribute
// context, so the result is safe inside `innerHTML` and inside quoted
// attribute values alike. The previous textContent/innerHTML trick left
// quotes untouched and let a `"` break out of `src="..."`.
(function () {
    'use strict';

    const HTML_ESCAPES = {
        '&': '&amp;',
        '<': '&lt;',
        '>': '&gt;',
        '"': '&quot;',
        "'": '&#39;',
    };

    function escapeHtml(value) {
        if (value === null || value === undefined) return '';
        return String(value).replace(/[&<>"']/g, (ch) => HTML_ESCAPES[ch]);
    }

    window.escapeHtml = escapeHtml;
})();
