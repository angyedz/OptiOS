package org.optimulator.optios;

import android.app.Activity;
import android.content.ActivityNotFoundException;
import android.content.BroadcastReceiver;
import android.content.ComponentName;
import android.content.Context;
import android.content.Intent;
import android.content.IntentFilter;
import android.content.SharedPreferences;
import android.content.pm.ApplicationInfo;
import android.content.pm.PackageManager;
import android.content.pm.ResolveInfo;
import android.content.res.ColorStateList;
import android.graphics.Color;
import android.graphics.Typeface;
import android.graphics.drawable.Drawable;
import android.graphics.drawable.GradientDrawable;
import android.graphics.drawable.RippleDrawable;
import android.graphics.drawable.StateListDrawable;
import android.os.Build;
import android.os.Bundle;
import android.provider.Settings;
import android.text.Editable;
import android.text.TextUtils;
import android.text.TextWatcher;
import android.util.TypedValue;
import android.view.Gravity;
import android.view.KeyEvent;
import android.view.View;
import android.view.ViewGroup;
import android.view.WindowInsets;
import android.view.inputmethod.EditorInfo;
import android.view.inputmethod.InputMethodManager;
import android.widget.AbsListView;
import android.widget.BaseAdapter;
import android.widget.EditText;
import android.widget.FrameLayout;
import android.widget.GridView;
import android.widget.HorizontalScrollView;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.TextView;
import android.widget.Toast;
import android.widget.PopupMenu;

import java.util.ArrayList;
import java.util.Collections;
import java.util.HashSet;
import java.util.List;
import java.util.Locale;
import java.util.Set;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;

/** No network, hidden APIs, privileged permissions, device profiles, or performance claims. */
public final class HomeActivity extends Activity {
    private static final int BG = 0xff121317, CARD = 0xff1d1f25, BORDER = 0xff363943,
            INK = 0xfff4f4f6, DIM = 0xffaeb2be, ACCENT = 0xffb9c9ff, DEEP = 0xff1a2442;
    private static final int MATCH = ViewGroup.LayoutParams.MATCH_PARENT, WRAP = ViewGroup.LayoutParams.WRAP_CONTENT;
    private final ExecutorService scanner = Executors.newSingleThreadExecutor();
    private Future<?> scan;
    private int generation;
    private List<App> apps = Collections.emptyList(), visible = Collections.emptyList();
    private Set<String> pinned;
    private SharedPreferences prefs;
    private Catalog.Tab tab = Catalog.Tab.ALL;
    private boolean loading = true, failed, receiverAdded;
    private LinearLayout root, empty, favoriteShelf, favoriteRow;
    private EditText search;
    private TextView count, resultPin, message, hint, retry;
    private final TextView[] tabs = new TextView[Catalog.Tab.values().length];
    private GridView grid;
    private Tiles tiles;

    static final class App extends Catalog.Entry {
        final ComponentName component;
        final Drawable icon;
        App(ComponentName c, String label, boolean game, Drawable icon) {
            super(c.flattenToString(), label, game); component = c; this.icon = icon;
        }
    }

    private final BroadcastReceiver changes = new BroadcastReceiver() {
        @Override public void onReceive(Context context, Intent intent) { reload(); }
    };

    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        prefs = getSharedPreferences("library", MODE_PRIVATE);
        pinned = new HashSet<>(prefs.getStringSet("pinned", Collections.emptySet()));
        if (state != null) {
            try { tab = Catalog.Tab.valueOf(state.getString("tab", "ALL")); }
            catch (IllegalArgumentException ignored) { tab = Catalog.Tab.ALL; }
        }
        compose();
        if (state != null) search.setText(state.getString("search", ""));
        render();
    }

    @Override protected void onStart() {
        super.onStart();
        IntentFilter f = new IntentFilter();
        f.addAction(Intent.ACTION_PACKAGE_ADDED); f.addAction(Intent.ACTION_PACKAGE_REMOVED);
        f.addAction(Intent.ACTION_PACKAGE_CHANGED); f.addAction(Intent.ACTION_PACKAGE_REPLACED);
        f.addDataScheme("package");
        if (Build.VERSION.SDK_INT >= 33) registerReceiver(changes, f, Context.RECEIVER_NOT_EXPORTED);
        else registerReceiver(changes, f);
        receiverAdded = true;
    }
    @Override protected void onResume() { super.onResume(); reload(); }
    @Override protected void onStop() {
        if (receiverAdded) { unregisterReceiver(changes); receiverAdded = false; }
        super.onStop();
    }
    @Override protected void onDestroy() {
        ++generation; if (scan != null) scan.cancel(true);
        scanner.shutdownNow(); super.onDestroy();
    }
    @Override protected void onSaveInstanceState(Bundle out) {
        super.onSaveInstanceState(out); out.putString("search", search.getText().toString());
        out.putString("tab", tab.name());
    }
    @Override protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent); setIntent(intent);
        if (intent.hasCategory(Intent.CATEGORY_HOME)) {
            tab = Catalog.Tab.ALL; search.setText(""); root.requestFocus(); hideKeyboard(); render();
        }
    }
    @Override public boolean onKeyDown(int code, KeyEvent event) {
        if (code == KeyEvent.KEYCODE_F && event.isCtrlPressed()) {
            search.requestFocus(); search.selectAll(); return true;
        }
        if (code == KeyEvent.KEYCODE_ESCAPE && (search.length() > 0 || search.hasFocus())) {
            search.setText(""); root.requestFocus(); hideKeyboard(); return true;
        }
        if (code == KeyEvent.KEYCODE_MENU && grid.getSelectedItemPosition() >= 0
                && grid.getSelectedItemPosition() < visible.size()) {
            togglePin(visible.get(grid.getSelectedItemPosition())); return true;
        }
        return super.onKeyDown(code, event);
    }
    private void hideKeyboard() {
        InputMethodManager ime = (InputMethodManager)getSystemService(INPUT_METHOD_SERVICE);
        if (ime != null) ime.hideSoftInputFromWindow(search.getWindowToken(), 0);
    }

    private int dp(float v) { return Math.round(v * getResources().getDisplayMetrics().density); }
    private GradientDrawable shape(int color, int edge, int radius) {
        GradientDrawable d = new GradientDrawable(); d.setColor(color); d.setCornerRadius(dp(radius));
        if (edge != Color.TRANSPARENT) d.setStroke(dp(1), edge);
        return d;
    }
    private Drawable control(int base, int edge, int radius) {
        StateListDrawable s = new StateListDrawable();
        s.addState(new int[]{android.R.attr.state_focused}, shape(base, ACCENT, radius));
        s.addState(new int[]{android.R.attr.state_selected}, shape(base, ACCENT, radius));
        s.addState(new int[]{}, shape(base, edge, radius));
        return new RippleDrawable(ColorStateList.valueOf(0x35b9c9ff), s, null);
    }
    private TextView label(CharSequence t, int size, int color, String font) {
        TextView v = new TextView(this); v.setText(t); v.setTextSize(TypedValue.COMPLEX_UNIT_SP, size);
        v.setTextColor(color); v.setTypeface(Typeface.create(font, Typeface.NORMAL));
        v.setIncludeFontPadding(false); return v;
    }
    private TextView button(int text) {
        TextView v = label(getString(text), 14, INK, "sans-serif-medium");
        v.setBackground(control(CARD, BORDER, 12)); v.setGravity(Gravity.CENTER);
        v.setPadding(dp(13), 0, dp(13), 0); v.setMinHeight(dp(46));
        v.setClickable(true); v.setFocusable(true); return v;
    }
    private LinearLayout stack(boolean vertical) {
        LinearLayout l = new LinearLayout(this);
        l.setOrientation(vertical ? LinearLayout.VERTICAL : LinearLayout.HORIZONTAL); return l;
    }
    private LinearLayout.LayoutParams lp(int w, int h) { return new LinearLayout.LayoutParams(w, h); }
    private void add(LinearLayout l, View v, int width, int height, int top) {
        LinearLayout.LayoutParams p = lp(width, height); p.topMargin = dp(top); l.addView(v, p);
    }
    private void compose() {
        // Explicitly handle system bars, cutouts, and the IME, including target-35 edge-to-edge.
        getWindow().getDecorView().setSystemUiVisibility(View.SYSTEM_UI_FLAG_LAYOUT_STABLE
                | View.SYSTEM_UI_FLAG_LAYOUT_FULLSCREEN | View.SYSTEM_UI_FLAG_LAYOUT_HIDE_NAVIGATION);
        root = stack(true); root.setBackgroundColor(BG); root.setFocusableInTouchMode(true);
        final int edge = dp(getResources().getConfiguration().screenWidthDp < 420 ? 16 : 24);
        final boolean shortScreen = getResources().getConfiguration().screenHeightDp < 500;
        final int gap = dp(shortScreen ? 5 : 12);
        root.setPadding(edge, gap, edge, gap);
        root.setOnApplyWindowInsetsListener((v, i) -> {
            int left, top, right, bottom;
            if (Build.VERSION.SDK_INT >= 30) {
                android.graphics.Insets a = i.getInsets(WindowInsets.Type.systemBars()
                        | WindowInsets.Type.displayCutout() | WindowInsets.Type.ime());
                left = a.left; top = a.top; right = a.right; bottom = a.bottom;
            } else {
                left = i.getSystemWindowInsetLeft(); top = i.getSystemWindowInsetTop();
                right = i.getSystemWindowInsetRight(); bottom = i.getSystemWindowInsetBottom();
            }
            v.setPadding(edge + left, gap + top, edge + right, gap + bottom); return i;
        });
        setContentView(root);
        LinearLayout top = stack(false);
        top.setGravity(Gravity.CENTER_VERTICAL);
        add(root, top, MATCH, WRAP, shortScreen ? 2 : 8);
        TextView title = label(getString(R.string.library), shortScreen ? 28 : 36, INK, "sans-serif-medium");
        top.addView(title, new LinearLayout.LayoutParams(0, WRAP, 1));
        TextView settings = button(R.string.settings);
        top.addView(settings, lp(WRAP, WRAP));
        settings.setOnClickListener(v -> showSettings(settings));

        search = new EditText(this); search.setSingleLine(true); search.setHint(R.string.search_hint);
        search.setTextSize(15); search.setTextColor(INK); search.setHintTextColor(DIM);
        search.setBackground(control(CARD, BORDER, 12)); search.setPadding(dp(14), 0, dp(14), 0);
        Drawable glass = getDrawable(android.R.drawable.ic_menu_search);
        if (glass != null) {
            glass = glass.mutate(); glass.setTint(DIM); glass.setBounds(0, 0, dp(20), dp(20));
            search.setCompoundDrawablesRelative(glass, null, null, null); search.setCompoundDrawablePadding(dp(10));
        }
        search.setInputType(android.text.InputType.TYPE_CLASS_TEXT);
        search.setImeOptions(EditorInfo.IME_ACTION_SEARCH | EditorInfo.IME_FLAG_NO_EXTRACT_UI
                | EditorInfo.IME_FLAG_NO_FULLSCREEN);
        search.setOnEditorActionListener((v, action, event) -> {
            if (action != EditorInfo.IME_ACTION_SEARCH) return false;
            hideKeyboard(); grid.requestFocus(); return true;
        });
        int searchHeight = dp(shortScreen ? 44 : 48);
        LinearLayout searchLine = stack(false);
        searchLine.addView(search, new LinearLayout.LayoutParams(0, searchHeight, 1));
        TextView clearSearch = button(R.string.clear_search);
        clearSearch.setContentDescription(getString(R.string.clear_search));
        clearSearch.setVisibility(View.GONE);
        LinearLayout.LayoutParams clearParams = lp(WRAP, searchHeight);
        clearParams.setMarginStart(dp(8));
        searchLine.addView(clearSearch, clearParams);
        clearSearch.setOnClickListener(v -> {
            search.setText("");
            hideKeyboard();
            root.requestFocus();
        });
        add(root, searchLine, MATCH, WRAP, shortScreen ? 5 : 12);
        favoriteShelf = stack(true);
        TextView favoriteTitle = label(getString(R.string.pinned), 13, DIM, "sans-serif-medium");
        add(favoriteShelf, favoriteTitle, MATCH, WRAP, 0);
        HorizontalScrollView favorites = new HorizontalScrollView(this);
        favorites.setHorizontalScrollBarEnabled(false);
        favoriteRow = stack(false);
        favorites.addView(favoriteRow);
        add(favoriteShelf, favorites, MATCH, WRAP, 5);
        add(root, favoriteShelf, MATCH, WRAP, shortScreen ? 8 : 15);

        HorizontalScrollView slider = new HorizontalScrollView(this);
        slider.setHorizontalScrollBarEnabled(false); LinearLayout row = stack(false);
        slider.addView(row); add(root, slider, MATCH, WRAP, shortScreen ? 3 : 9);
        count = label("", 13, DIM, "sans-serif");
        int[] titles = {R.string.all_apps, R.string.games, R.string.pinned};
        for (Catalog.Tab t : Catalog.Tab.values()) {
            TextView b = button(titles[t.ordinal()]); b.setSingleLine(true);
            tabs[t.ordinal()] = b; LinearLayout.LayoutParams p = lp(WRAP, dp(shortScreen ? 41 : 46));
            if (t != Catalog.Tab.ALL) p.setMarginStart(dp(7));
            row.addView(b, p);
            b.setOnClickListener(v -> { tab = t; hideKeyboard(); render(); grid.setSelection(0); });
        }
        LinearLayout results = stack(false);
        results.setGravity(Gravity.CENTER_VERTICAL);
        results.addView(count, new LinearLayout.LayoutParams(0, WRAP, 1));
        resultPin = button(R.string.pin_action);
        resultPin.setVisibility(View.GONE);
        resultPin.setOnClickListener(v -> {
            if (search.length() > 0 && visible.size() == 1) togglePin(visible.get(0));
        });
        results.addView(resultPin, lp(WRAP, dp(36)));
        add(root, results, MATCH, WRAP, shortScreen ? 4 : 9);
        FrameLayout body = new FrameLayout(this);
        LinearLayout.LayoutParams bodyParams = new LinearLayout.LayoutParams(MATCH, 0, 1);
        bodyParams.topMargin = dp(shortScreen ? 5 : 12); root.addView(body, bodyParams);
        grid = new GridView(this); grid.setNumColumns(GridView.AUTO_FIT);
        grid.setColumnWidth(dp(shortScreen ? 96 : 112)); grid.setStretchMode(GridView.STRETCH_COLUMN_WIDTH);
        grid.setHorizontalSpacing(dp(8)); grid.setVerticalSpacing(dp(8)); grid.setPadding(0, 0, 0, dp(4));
        grid.setVerticalScrollBarEnabled(true); grid.setClipToPadding(false);
        grid.setSelector(control(Color.TRANSPARENT, ACCENT, 13)); grid.setDrawSelectorOnTop(true);
        body.addView(grid, new FrameLayout.LayoutParams(MATCH, MATCH));
        tiles = new Tiles(); grid.setAdapter(tiles);
        grid.setOnItemClickListener((parent, item, pos, id) -> { if (pos < visible.size()) launch(visible.get(pos)); });
        grid.setOnItemLongClickListener((parent, item, pos, id) -> {
            if (pos >= visible.size()) return false;
            showAppMenu(item, visible.get(pos)); return true;
        });
        empty = stack(true); empty.setGravity(Gravity.CENTER); empty.setPadding(dp(16), 0, dp(16), 0);
        message = label("", 19, INK, "sans-serif-medium"); message.setGravity(Gravity.CENTER);
        hint = label("", 14, DIM, "sans-serif"); hint.setGravity(Gravity.CENTER);
        add(empty, message, MATCH, WRAP, 0); add(empty, hint, MATCH, WRAP, 7);
        retry = button(R.string.retry); retry.setOnClickListener(v -> reload()); add(empty, retry, WRAP, WRAP, 10);
        body.addView(empty, new FrameLayout.LayoutParams(MATCH, MATCH));
        search.addTextChangedListener(new TextWatcher() {
            public void beforeTextChanged(CharSequence s, int start, int count, int after) {}
            public void afterTextChanged(Editable s) {}
            public void onTextChanged(CharSequence s, int start, int before, int count) {
                clearSearch.setVisibility(s.length() == 0 ? View.GONE : View.VISIBLE);
                render(); grid.setSelection(0);
            }
        });
        root.requestFocus();
    }
    private void reload() {
        final int request = ++generation;
        final boolean showSystem = prefs.getBoolean("show_system_apps", false);
        if (scan != null) scan.cancel(true);
        if (apps.isEmpty()) { loading = true; failed = false; render(); }
        scan = scanner.submit(() -> {
            List<App> found = new ArrayList<>(); PackageManager pm = getPackageManager();
            boolean error = false;
            try {
                Intent intent = new Intent(Intent.ACTION_MAIN).addCategory(Intent.CATEGORY_LAUNCHER);
                for (ResolveInfo ri : pm.queryIntentActivities(intent, 0)) {
                    if (Thread.currentThread().isInterrupted()) return;
                    if (ri.activityInfo == null || !ri.activityInfo.exported
                            || ri.activityInfo.packageName.equals(getPackageName())) continue;
                    ComponentName c = new ComponentName(ri.activityInfo.packageName, ri.activityInfo.name);
                    try {
                        ApplicationInfo ai = ri.activityInfo.applicationInfo;
                        if (ai == null) continue;
                        boolean game = ai.category == ApplicationInfo.CATEGORY_GAME
                                || (ai.flags & ApplicationInfo.FLAG_IS_GAME) != 0;
                        boolean preinstalled = (ai.flags & (ApplicationInfo.FLAG_SYSTEM
                                | ApplicationInfo.FLAG_UPDATED_SYSTEM_APP)) != 0;
                        if (!Catalog.visibleOnHome(c.getPackageName(), preinstalled, game, showSystem)) continue;
                        CharSequence title = ri.loadLabel(pm);
                        found.add(new App(c, title == null ? c.getPackageName() : title.toString(),
                                game, ri.loadIcon(pm)));
                    } catch (android.content.res.Resources.NotFoundException ignored) {
                        // A package can be removed between enumeration and label/icon lookup.
                    }
                }
            } catch (RuntimeException e) { error = true; }
            final boolean unsuccessful = error;
            runOnUiThread(() -> {
                if (request != generation || isDestroyed()) return;
                apps = found; failed = unsuccessful; loading = false; render();
            });
        });
    }

    private void render() {
        if (tiles == null) return;
        visible = Catalog.select(apps, tab, search.getText().toString(), pinned, Locale.getDefault());
        tiles.notifyDataSetChanged();
        renderFavorites();
        count.setText(loading || failed ? "" : getResources().getQuantityString(R.plurals.count_apps, visible.size(), visible.size()));
        count.setVisibility(loading || failed || visible.isEmpty() ? View.GONE : View.VISIBLE);
        boolean singleResult = search.length() > 0 && visible.size() == 1;
        resultPin.setVisibility(singleResult ? View.VISIBLE : View.GONE);
        if (singleResult) {
            App app = visible.get(0);
            boolean marked = pinned.contains(app.key);
            resultPin.setText(marked ? R.string.unpin_action : R.string.pin_action);
            resultPin.setContentDescription(getString(marked ? R.string.unpin_specific : R.string.pin_specific, app.label));
        }

        for (Catalog.Tab t : Catalog.Tab.values()) {
            TextView b = tabs[t.ordinal()]; boolean active = t == tab;
            b.setSelected(active); b.setTextColor(active ? DEEP : INK);
            b.setBackground(control(active ? ACCENT : CARD, active ? ACCENT : BORDER, 12));
        }
        boolean blank = visible.isEmpty();
        grid.setVisibility(blank ? View.GONE : View.VISIBLE); empty.setVisibility(blank ? View.VISIBLE : View.GONE);
        if (!blank) return;
        int headline, help = 0;
        if (failed) headline = R.string.load_error;
        else if (loading) headline = R.string.loading;
        else if (!Catalog.fold(search.getText().toString()).isEmpty()) { headline = R.string.no_match; help = R.string.empty_hint; }
        else if (tab == Catalog.Tab.GAMES) { headline = R.string.no_games; help = R.string.games_hint; }
        else if (tab == Catalog.Tab.PINNED) { headline = R.string.no_pins; help = R.string.pin_hint; }
        else { headline = R.string.no_apps; help = R.string.apps_hint; }
        message.setText(headline); hint.setVisibility(help == 0 ? View.GONE : View.VISIBLE);
        if (help != 0) hint.setText(help);
        retry.setVisibility(failed ? View.VISIBLE : View.GONE);
    }
    private void showSettings(View anchor) {
        PopupMenu menu = new PopupMenu(this, anchor);
        menu.getMenu().add(R.string.android_settings).setOnMenuItemClickListener(item -> {
            openSettings(new Intent(Settings.ACTION_SETTINGS));
            return true;
        });
        boolean showSystem = prefs.getBoolean("show_system_apps", false);
        menu.getMenu().add(R.string.show_system_apps).setCheckable(true).setChecked(showSystem)
                .setOnMenuItemClickListener(item -> {
                    prefs.edit().putBoolean("show_system_apps", !showSystem).apply();
                    reload();
                    return true;
                });
        menu.getMenu().add(R.string.home_settings).setOnMenuItemClickListener(item -> {
            openSettings(new Intent(Settings.ACTION_HOME_SETTINGS));
            return true;
        });
        menu.show();
    }

    private void openSettings(Intent intent) {
        try {
            startActivity(intent);
        } catch (ActivityNotFoundException | SecurityException e) {
            say(R.string.settings_failed);
        }
    }

    private void showAppMenu(View anchor, App app) {
        CharSequence[] actions = {
                getText(pinned.contains(app.key) ? R.string.unpin_action : R.string.pin_action),
                getText(R.string.app_info_action)
        };
        new android.app.AlertDialog.Builder(this).setTitle(app.label)
                .setItems(actions, (dialog, which) -> {
                    if (which == 0) togglePin(app);
                    else openSettings(new Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS,
                            android.net.Uri.fromParts("package", app.component.getPackageName(), null)));
                }).show();
    }

    private void renderFavorites() {
        boolean show = tab == Catalog.Tab.ALL && search.length() == 0 && !pinned.isEmpty();
        favoriteShelf.setVisibility(show ? View.VISIBLE : View.GONE);
        if (!show) return;
        // Keep the compact shelf separate from the complete Pinned catalog.
        List<App> favorites = Catalog.select(apps, Catalog.Tab.PINNED, "", pinned, Locale.getDefault());
        favoriteRow.removeAllViews();
        for (App app : favorites) {
            TextView tile = button(R.string.pinned);
            tile.setText(app.label);
            tile.setSingleLine(true);
            tile.setEllipsize(TextUtils.TruncateAt.END);
            tile.setMaxWidth(dp(190));
            if (app.icon != null && app.icon.getConstantState() != null) {
                Drawable icon = app.icon.getConstantState().newDrawable(getResources());
                icon.setBounds(0, 0, dp(23), dp(23));
                tile.setCompoundDrawablesRelative(icon, null, null, null);
                tile.setCompoundDrawablePadding(dp(9));
            }
            LinearLayout.LayoutParams p = lp(WRAP, dp(48));
            p.setMarginEnd(dp(8));
            favoriteRow.addView(tile, p);
            tile.setOnClickListener(view -> launch(app));
            tile.setOnLongClickListener(view -> { showAppMenu(view, app); return true; });
        }
        if (favorites.isEmpty()) favoriteShelf.setVisibility(View.GONE);
    }

    private void launch(App a) {
        try {
            startActivity(Intent.makeMainActivity(a.component)
                    .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_RESET_TASK_IF_NEEDED));
        } catch (ActivityNotFoundException | SecurityException e) { say(R.string.open_failed); reload(); }
    }
    private void togglePin(App a) {
        boolean add = !pinned.remove(a.key); if (add) pinned.add(a.key);
        prefs.edit().putStringSet("pinned", new HashSet<>(pinned)).apply();
        Toast.makeText(this, getString(add ? R.string.pin_done : R.string.unpin_done, a.label), Toast.LENGTH_SHORT).show();
        render();
    }
    private void say(int text) { Toast.makeText(this, text, Toast.LENGTH_SHORT).show(); }
    private final class Tiles extends BaseAdapter {
        public int getCount() { return visible.size(); }
        public App getItem(int i) { return visible.get(i); }
        public long getItemId(int i) { return i; }
        public View getView(int i, View convert, ViewGroup parent) {
            Tile v = convert instanceof Tile ? (Tile)convert : new Tile(); App a = getItem(i);
            boolean pin = pinned.contains(a.key);
            v.icon.setImageDrawable(a.icon); v.name.setText(a.label);
            v.setContentDescription(pin ? getString(R.string.pinned_description, a.label) : a.label);
            v.pinButton.setVisibility(pin ? View.VISIBLE : View.INVISIBLE);
            v.setOnClickListener(item -> launch(a));
            v.setOnLongClickListener(item -> { showAppMenu(item, a); return true; });
            return v;
        }
    }
    private final class Tile extends LinearLayout {
        final ImageView icon;
        final TextView name, pinButton;
        Tile() {
            super(HomeActivity.this); setOrientation(VERTICAL); setGravity(Gravity.CENTER);
            setPadding(dp(7), dp(9), dp(7), dp(9));
            setLayoutParams(new AbsListView.LayoutParams(MATCH, WRAP));
            setMinimumHeight(dp(96));
            FrameLayout top = new FrameLayout(HomeActivity.this);
            addView(top, lp(MATCH, dp(52)));
            icon = new ImageView(HomeActivity.this);
            icon.setScaleType(ImageView.ScaleType.FIT_CENTER);
            icon.setImportantForAccessibility(View.IMPORTANT_FOR_ACCESSIBILITY_NO);
            top.addView(icon, new FrameLayout.LayoutParams(dp(46), dp(46), Gravity.CENTER));
            pinButton = label("☆", 18, DIM, "sans-serif-medium");
            pinButton.setGravity(Gravity.CENTER);
            pinButton.setText("★");
            pinButton.setTextColor(ACCENT);
            pinButton.setImportantForAccessibility(View.IMPORTANT_FOR_ACCESSIBILITY_NO);
            top.addView(pinButton, new FrameLayout.LayoutParams(dp(32), dp(48), Gravity.TOP | Gravity.END));
            name = label("", 13, INK, "sans-serif"); name.setSingleLine(true); name.setGravity(Gravity.CENTER);
            name.setEllipsize(TextUtils.TruncateAt.END); add(this, name, MATCH, WRAP, 7);
        }
    }
}
