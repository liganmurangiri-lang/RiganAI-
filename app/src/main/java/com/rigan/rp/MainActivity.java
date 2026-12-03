package com.rigan.rp;

import android.app.Activity;
import android.content.SharedPreferences;
import android.graphics.Color;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.webkit.JavascriptInterface;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;

public class MainActivity extends Activity {
    private WebView web;
    private SharedPreferences prefs;
    private final Handler handler = new Handler(Looper.getMainLooper());
    private int tries = 0;

    static final String CSS = "body{background:#0b0b14;color:#e8e8f2;font-family:sans-serif;"
            + "display:flex;flex-direction:column;align-items:center;justify-content:center;"
            + "height:100vh;margin:0;text-align:center;padding:20px}"
            + "h1{letter-spacing:4px}b{color:#8b5cf6}"
            + "input{width:100%;max-width:420px;padding:12px;border-radius:10px;border:1px solid #262638;"
            + "background:#0e0e18;color:#e8e8f2;font-size:16px;box-sizing:border-box}"
            + "button{background:#8b5cf6;color:#fff;border:0;border-radius:10px;padding:12px 18px;"
            + "font-size:16px;margin:8px}p{color:#8a8aa5}";
    static final String HEAD = "<html><head><meta name='viewport' content='width=device-width,initial-scale=1'>"
            + "<style>" + CSS + "</style></head><body><h1>RIGAN <b>RP</b></h1>";

    static final String SETUP = HEAD
            + "<p>Weka URL ya huduma yako ya Render</p>"
            + "<input id='u' placeholder='https://jina-lako.onrender.com' autocapitalize='none'>"
            + "<button onclick=\"Android.save(document.getElementById('u').value)\">Hifadhi</button></body></html>";

    static final String LOADING = HEAD
            + "<p>Seva inaamka...<br>Mpango wa bure unaweza kuchukua hadi sekunde 60.</p></body></html>";

    static final String ERROR = HEAD
            + "<p>Imeshindwa kuunganisha.<br>Angalia mtandao au URL.</p>"
            + "<button onclick='Android.retry()'>Jaribu tena</button>"
            + "<button onclick='Android.change()'>Badilisha URL</button></body></html>";

    @Override
    protected void onCreate(Bundle b) {
        super.onCreate(b);
        getWindow().setStatusBarColor(Color.parseColor("#0B0B14"));
        getWindow().setNavigationBarColor(Color.parseColor("#0B0B14"));
        prefs = getSharedPreferences("rigan", MODE_PRIVATE);

        web = new WebView(this);
        web.setBackgroundColor(Color.parseColor("#0B0B14"));
        WebSettings s = web.getSettings();
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(true);
        web.addJavascriptInterface(new Bridge(), "Android");
        web.setWebViewClient(new WebViewClient() {
            @Override
            public void onReceivedError(WebView v, WebResourceRequest r, WebResourceError e) {
                if (!r.isForMainFrame()) return;
                if (tries < 15) {
                    tries++;
                    showHtml(LOADING);
                    handler.postDelayed(() -> load(), 4000);
                } else {
                    showHtml(ERROR);
                }
            }

            @Override
            public void onPageFinished(WebView v, String url) {
                if (url != null && !url.startsWith("about:")) tries = 0;
            }
        });
        setContentView(web);

        if (prefs.getString("url", null) == null) showHtml(SETUP); else load();
    }

    private void load() {
        String u = prefs.getString("url", null);
        if (u == null) showHtml(SETUP); else web.loadUrl(u);
    }

    private void showHtml(String html) {
        web.loadDataWithBaseURL("about:blank", html, "text/html", "utf-8", null);
    }

    private class Bridge {
        @JavascriptInterface
        public void save(String url) {
            String u = url == null ? "" : url.trim();
            if (u.isEmpty()) return;
            if (!u.startsWith("http://") && !u.startsWith("https://")) u = "https://" + u;
            final String fu = u;
            runOnUiThread(() -> {
                prefs.edit().putString("url", fu).apply();
                tries = 0;
                load();
            });
        }

        @JavascriptInterface
        public void retry() {
            runOnUiThread(() -> { tries = 0; load(); });
        }

        @JavascriptInterface
        public void change() {
            runOnUiThread(() -> { prefs.edit().remove("url").apply(); showHtml(SETUP); });
        }
    }

    @Override
    public void onBackPressed() {
        if (web.canGoBack()) web.goBack(); else super.onBackPressed();
    }
  }
