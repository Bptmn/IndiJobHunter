# Included in every location (an add_header there would drop the server's). docs/security.md.
# Styles allow 'unsafe-inline': Radix's dialogs inject a <style> element whose content varies (the
# scroll lock behind the menu on a phone); scripts stay limited to this origin.
add_header Content-Security-Policy "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; font-src 'self'; connect-src 'self'; object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'" always;
add_header Strict-Transport-Security "max-age=31536000; includeSubDomains" always;
add_header X-Content-Type-Options "nosniff" always;
add_header Referrer-Policy "strict-origin-when-cross-origin" always;
add_header Permissions-Policy "camera=(), microphone=(), geolocation=()" always;
# The app's window shares no browsing context with a page of another origin that opened it.
add_header Cross-Origin-Opener-Policy "same-origin" always;
