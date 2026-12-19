package org.optimulator.optios;

import java.text.Collator;
import java.text.Normalizer;
import java.util.ArrayList;
import java.util.Collections;
import java.util.HashSet;
import java.util.List;
import java.util.Locale;
import java.util.Set;
import java.util.regex.Pattern;

/** Pure Java projection over launchable activity components, not every installed package. */
final class Catalog {
    enum Tab { ALL, GAMES, PINNED }
    static class Entry {
        final String key, label, queryText;
        final boolean game;
        Entry(String key, String label, boolean game) {
            this.key = key; this.label = label; this.game = game;
            this.queryText = fold(label + " " + key);
        }
    }
    /** Only projects launchable entries; never uninstalls or disables a package. */
    static boolean visibleOnHome(String pkg, boolean preinstalled, boolean game, boolean showSystem) {
        return !preinstalled || game || showSystem || "com.android.settings".equals(pkg)
                || "com.android.vending".equals(pkg);
    }
    private static final Pattern MARKS = Pattern.compile("\\p{M}+");
    static String fold(String s) {
        return MARKS.matcher(Normalizer.normalize(s, Normalizer.Form.NFD))
                .replaceAll("").toLowerCase(Locale.ROOT).trim();
    }
    static <T extends Entry> List<T> select(List<T> input, Tab tab, String search,
                                           Set<String> pinned, Locale locale) {
        String q = fold(search);
        List<T> out = new ArrayList<>();
        Set<String> seen = new HashSet<>();
        for (T e : input) {
            if ((tab == Tab.GAMES && !e.game) || (tab == Tab.PINNED && !pinned.contains(e.key))
                    || (!q.isEmpty() && !e.queryText.contains(q)) || !seen.add(e.key)) continue;
            out.add(e);
        }
        final Collator ordering = Collator.getInstance(locale);
        Collections.sort(out, (a, b) -> {
            int byLabel = ordering.compare(a.label, b.label);
            return byLabel != 0 ? byLabel : a.key.compareTo(b.key);
        });
        return out;
    }
    private Catalog() {}
}
