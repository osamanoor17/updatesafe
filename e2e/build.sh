#!/usr/bin/env bash
# Builds v1.apk, v2.apk and v3.apk of the sample app with the plain SDK tools.
set -euo pipefail
cd "$(dirname "$0")"
tools="$ANDROID_HOME/build-tools/$(ls "$ANDROID_HOME/build-tools" | sort -V | tail -1)"
jar="$ANDROID_HOME/platforms/android-34/android.jar"
rm -rf out && mkdir -p out/classes
javac --release 8 -classpath "$jar" -d out/classes src/com/example/sample/Main.java
"$tools/d8" --min-api 26 --lib "$jar" --output out out/classes/com/example/sample/*.class
keytool -genkeypair -keystore out/key.jks -storepass android -keypass android \
  -alias key -keyalg RSA -validity 30 -dname CN=sample
for version in 1 2 3; do
  cat > out/AndroidManifest.xml <<XML
<manifest xmlns:android="http://schemas.android.com/apk/res/android" package="com.example.sample"
    android:versionCode="$version" android:versionName="$version">
  <uses-sdk android:minSdkVersion="26" android:targetSdkVersion="34"/>
  <application android:debuggable="true" android:label="Sample">
    <activity android:name=".Main" android:exported="true">
      <intent-filter>
        <action android:name="android.intent.action.MAIN"/>
        <category android:name="android.intent.category.LAUNCHER"/>
      </intent-filter>
    </activity>
  </application>
</manifest>
XML
  "$tools/aapt2" link -I "$jar" --manifest out/AndroidManifest.xml -o out/unaligned.apk
  (cd out && zip -q unaligned.apk classes.dex)
  "$tools/zipalign" -f 4 out/unaligned.apk "out/v$version.apk"
  "$tools/apksigner" sign --ks out/key.jks --ks-pass pass:android "out/v$version.apk"
done
