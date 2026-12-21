package app.optionslab.mobile;

import android.app.Activity;
import android.content.Intent;
import android.content.SharedPreferences;
import android.net.Uri;
import android.os.Bundle;
import android.text.Html;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.webkit.WebChromeClient;

/**
 * Options Lab for Android: a full-screen window onto the phone interface (/m/) of the Options Lab server.
 * All data and calculations stay on the server; the app adds a launcher icon, Back-button navigation,
 * an offline/retry screen and a setting for the server address.
 *
 * Internal links use the scheme optionslab:// (retry, settings, set server); they are only handled here,
 * never sent to the network.
 */
public class MainActivity extends Activity {
    private static final String PREFS = "optionslab";
    private static final String KEY_SERVER = "server";
    private WebView web;

    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        web = new WebView(this);
        setContentView(web);

        WebSettings s = web.getSettings();
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(true);          // the access token and drafts are kept in localStorage
        s.setDatabaseEnabled(true);
        s.setAllowFileAccess(false);
        s.setAllowContentAccess(false);
        s.setUserAgentString(s.getUserAgentString() + " OptionsLabAndroid/" + BuildConfig.VERSION_NAME);
        web.setBackgroundColor(0xFF0F1115);
        web.setWebChromeClient(new WebChromeClient());   // JavaScript alert/confirm dialogs
        web.setWebViewClient(new Client());

        if (state != null && web.restoreState(state) != null) return;
        open();
    }

    private String server() {
        SharedPreferences p = getSharedPreferences(PREFS, MODE_PRIVATE);
        return p.getString(KEY_SERVER, BuildConfig.DEFAULT_SERVER);
    }

    private void open() {
        web.loadUrl(server() + "/m/");
    }

    private boolean isServerUrl(Uri u) {
        Uri base = Uri.parse(server());
        return base.getHost() != null && base.getHost().equalsIgnoreCase(u.getHost())
                && base.getScheme() != null && base.getScheme().equalsIgnoreCase(u.getScheme());
    }

    /** Local page shown when the server cannot be reached, also used to change the server address. */
    private void showLocalPage(String title, String detail) {
        String cur = Html.escapeHtml(server());
        String html = "<!doctype html><html><head><meta name='viewport' content='width=device-width,initial-scale=1'>"
                + "<style>body{background:#0f1115;color:#e8e9eb;font:16px -apple-system,Roboto,sans-serif;padding:24px}"
                + "h2{margin:0 0 8px}p{color:#9ca0a8}a.b,button{display:block;text-align:center;background:#338ced;color:#fff;"
                + "border:0;border-radius:10px;padding:14px;font-size:16px;text-decoration:none;margin:14px 0;width:100%}"
                + "input{width:100%;box-sizing:border-box;font-size:16px;padding:12px;border-radius:10px;border:1px solid #2a2e36;"
                + "background:#1e222a;color:#e8e9eb}small{color:#6c717b}</style></head><body>"
                + "<h2>" + Html.escapeHtml(title) + "</h2><p>" + Html.escapeHtml(detail) + "</p>"
                + "<a class='b' href='optionslab://retry'>Retry</a>"
                + "<form action='optionslab://set' method='get'><p>Server address</p>"
                + "<input name='url' value='" + cur + "' autocapitalize='none' autocorrect='off' inputmode='url'>"
                + "<button type='submit'>Save and connect</button></form>"
                + "<small>A free server that has been idle takes about a minute to start. "
                + "Use https:// addresses only.</small></body></html>";
        web.loadDataWithBaseURL("about:blank", html, "text/html", "utf-8", null);
    }

    private boolean handleInternal(Uri u) {
        String action = u.getHost() == null ? "" : u.getHost();
        switch (action) {
            case "retry":
                open();
                return true;
            case "settings":
                showLocalPage("App settings", "The app opens the Options Lab server below.");
                return true;
            case "set": {
                String url = u.getQueryParameter("url");
                if (url != null) {
                    url = url.trim();
                    while (url.endsWith("/")) url = url.substring(0, url.length() - 1);
                    if (url.endsWith("/m")) url = url.substring(0, url.length() - 2);
                    if (url.startsWith("https://") && url.length() > 8) {
                        getSharedPreferences(PREFS, MODE_PRIVATE).edit().putString(KEY_SERVER, url).apply();
                        open();
                    } else {
                        showLocalPage("Address not accepted", "Enter the full https:// address of your Options Lab server.");
                    }
                }
                return true;
            }
            default:
                return true;
        }
    }

    private class Client extends WebViewClient {
        @Override
        public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest req) {
            Uri u = req.getUrl();
            if ("optionslab".equals(u.getScheme())) return handleInternal(u);
            if (isServerUrl(u)) return false;                 // our server: stay in the app
            try {                                             // anything else: system browser
                startActivity(new Intent(Intent.ACTION_VIEW, u));
            } catch (Exception ignored) { }
            return true;
        }

        @Override
        public void onReceivedError(WebView view, WebResourceRequest req, WebResourceError err) {
            if (req.isForMainFrame()) {
                showLocalPage("Cannot reach the server", String.valueOf(err.getDescription()));
            }
        }
    }

    @Override
    public void onBackPressed() {
        if (web.canGoBack()) web.goBack();
        else super.onBackPressed();
    }

    @Override
    protected void onSaveInstanceState(Bundle out) {
        super.onSaveInstanceState(out);
        web.saveState(out);
    }
}
