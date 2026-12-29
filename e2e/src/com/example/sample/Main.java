package com.example.sample;

import android.app.Activity;
import android.content.SharedPreferences;
import android.database.sqlite.SQLiteDatabase;
import android.os.Bundle;

/** versionCode 1 is the old release, 2 updates safely, 3 destroys data on purpose. */
public class Main extends Activity {
    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        int version;
        try {
            version = getPackageManager().getPackageInfo(getPackageName(), 0).versionCode;
        } catch (Exception e) {
            throw new RuntimeException(e);
        }
        SharedPreferences prefs = getSharedPreferences("app", MODE_PRIVATE);
        if (getIntent().getBooleanExtra("seed", false)) {
            prefs.edit().putString("token", "abc").putInt("level", 7).commit();
            fill("game.db", "a", "b", "c");
            fill("geocache.db", "found");
        } else if (version == 2 && prefs.contains("token")) {
            prefs.edit().putBoolean("migrated", true).commit();
            SQLiteDatabase db = openOrCreateDatabase("game.db", MODE_PRIVATE, null);
            if (db.getVersion() < 2) {
                db.execSQL("ALTER TABLE saves ADD COLUMN stars INTEGER DEFAULT 0");
                db.setVersion(2);
            }
            db.close();
        } else if (version == 3) {
            prefs.edit().remove("level").commit();
            fill("game.db", "x", "y", "z");
            deleteDatabase("geocache.db");
        }
    }

    private void fill(String name, String... rows) {
        SQLiteDatabase db = openOrCreateDatabase(name, MODE_PRIVATE, null);
        db.execSQL("CREATE TABLE IF NOT EXISTS saves (name TEXT)");
        db.execSQL("DELETE FROM saves");
        for (String row : rows) {
            db.execSQL("INSERT INTO saves (name) VALUES (?)", new Object[] {row});
        }
        db.close();
    }
}
