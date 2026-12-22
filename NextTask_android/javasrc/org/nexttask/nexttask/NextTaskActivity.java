package org.nexttask.nexttask;

import org.kivy.android.PythonActivity;

import android.content.Intent;
import android.content.ClipData;
import android.database.Cursor;
import android.net.Uri;
import android.os.Bundle;
import android.provider.DocumentsContract;
import android.provider.OpenableColumns;

import java.io.File;
import java.io.FileInputStream;
import java.io.InputStream;
import java.io.OutputStream;
import java.io.FileOutputStream;
import java.util.ArrayList;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

import org.json.JSONArray;
import org.json.JSONObject;

public class NextTaskActivity extends PythonActivity {

    private static NextTaskActivity instance;

    private static final int REQUEST_FILES = 4101;
    private static final int REQUEST_FOLDER = 4102;
    private static final int REQUEST_SAVE_FILE = 4103;
    private static final int REQUEST_EXPORT_FOLDER = 4104;

    private static String pendingResult = null;

    private static final ExecutorService executor =
            Executors.newSingleThreadExecutor();

    private static void start(Intent intent, int code) {
        if (instance == null) {
            setError("NextTaskActivity is not running (check AndroidManifest)");
            return;
        }
        instance.runOnUiThread(() -> {
            try {
                instance.startActivityForResult(intent, code);
            } catch (Exception e) {
                setError(e.toString());
            }
        });
    }
            
    @Override
    public void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        instance = this;
    }

    public static void launchFiles(String mimeType) {
        Intent intent = new Intent(Intent.ACTION_OPEN_DOCUMENT);
        intent.addCategory(Intent.CATEGORY_OPENABLE);
        intent.setType(mimeType);
        intent.putExtra(Intent.EXTRA_ALLOW_MULTIPLE, true);

        intent.addFlags(
            Intent.FLAG_GRANT_READ_URI_PERMISSION
        );

        start(intent, REQUEST_FILES);
    }

    public static void launchFolder() {
        Intent intent = new Intent(Intent.ACTION_OPEN_DOCUMENT_TREE);

        intent.addFlags(
            Intent.FLAG_GRANT_READ_URI_PERMISSION |
            Intent.FLAG_GRANT_WRITE_URI_PERMISSION
        );

        start(intent, REQUEST_FOLDER);
    }

    public static void launchSaveFile(String mimeType, String fileName) {
        Intent intent = new Intent(Intent.ACTION_CREATE_DOCUMENT);

        intent.addCategory(Intent.CATEGORY_OPENABLE);
        intent.setType(mimeType);
        intent.putExtra(Intent.EXTRA_TITLE, fileName);

        intent.addFlags(
            Intent.FLAG_GRANT_READ_URI_PERMISSION |
            Intent.FLAG_GRANT_WRITE_URI_PERMISSION
        );

        start(intent, REQUEST_SAVE_FILE);
    }

    public static void launchExportFolder() {
        Intent intent = new Intent(Intent.ACTION_OPEN_DOCUMENT_TREE);

        intent.addFlags(
            Intent.FLAG_GRANT_READ_URI_PERMISSION |
            Intent.FLAG_GRANT_WRITE_URI_PERMISSION
        );

        start(intent, REQUEST_EXPORT_FOLDER);
    }

    public static void openFile(String path) throws Exception {
        if (instance == null) {
            throw new Exception("Activity unavailable");
        }

        String root = instance.getFilesDir().getCanonicalPath() + File.separator;
        String full = new File(path).getCanonicalPath();
        if (!full.startsWith(root)) {
            throw new Exception("File is outside app storage: " + full);
        }

        Uri uri = new Uri.Builder()
            .scheme("content")
            .authority(instance.getPackageName() + ".notes")
            .encodedPath(Uri.encode(full.substring(root.length()), "/"))
            .build();

        Intent intent = new Intent(Intent.ACTION_VIEW);
        intent.setDataAndType(uri, instance.getContentResolver().getType(uri));
        intent.addFlags(
            Intent.FLAG_GRANT_READ_URI_PERMISSION |
            Intent.FLAG_GRANT_WRITE_URI_PERMISSION
        );

        // Throws ActivityNotFoundException if no app handles this type
        instance.startActivity(intent);
    }

    public static void copyFolderToTree(String treeString, String sourcePath) {
        final NextTaskActivity activity = instance;
        if (activity == null) {
            setError("NextTaskActivity is not running (check AndroidManifest)");
            return;
        }

        executor.execute(() -> {
            try {
                Uri treeUri = Uri.parse(treeString);
                Uri root = DocumentsContract.buildDocumentUriUsingTree(
                    treeUri, DocumentsContract.getTreeDocumentId(treeUri));

                exportToDocument(activity, treeUri, root, new File(sourcePath));
                setResult("{\"ok\":true}");
            } catch (Exception e) {
                setError(e.toString());
            }
        });
    }

    // Creates or reuses `source` inside `parent`, overwriting existing files
    private static void exportToDocument(
            NextTaskActivity activity, Uri treeUri, Uri parent, File source)
            throws Exception {

        Uri target = findChild(activity, treeUri, parent, source.getName());

        if (target == null) {
            target = DocumentsContract.createDocument(
                activity.getContentResolver(),
                parent,
                source.isDirectory()
                    ? DocumentsContract.Document.MIME_TYPE_DIR
                    : "application/octet-stream",
                source.getName());
        }

        if (target == null) {
            throw new Exception("Cannot create: " + source.getName());
        }

        if (source.isDirectory()) {
            File[] children = source.listFiles();
            if (children == null) {
                throw new Exception("Cannot read: " + source);
            }
            for (File child : children) {
                exportToDocument(activity, treeUri, target, child);
            }
            return;
        }

        try (InputStream input = new FileInputStream(source);
             OutputStream output =
                 activity.getContentResolver().openOutputStream(target, "wt")) {

            if (output == null) {
                throw new Exception("Cannot open: " + source.getName());
            }

            byte[] buffer = new byte[8192];
            int count;
            while ((count = input.read(buffer)) != -1) {
                output.write(buffer, 0, count);
            }
        }
    }

    private static Uri findChild(
            NextTaskActivity activity, Uri treeUri, Uri parent, String name)
            throws Exception {

        Uri children = DocumentsContract.buildChildDocumentsUriUsingTree(
            treeUri, DocumentsContract.getDocumentId(parent));

        String[] projection = {
            DocumentsContract.Document.COLUMN_DOCUMENT_ID,
            DocumentsContract.Document.COLUMN_DISPLAY_NAME
        };

        try (Cursor cursor = activity.getContentResolver().query(
                children, projection, null, null, null)) {

            if (cursor == null) {
                throw new Exception("Cannot list folder contents");
            }

            while (cursor.moveToNext()) {
                if (name.equals(cursor.getString(1))) {
                    return DocumentsContract.buildDocumentUriUsingTree(
                        treeUri, cursor.getString(0));
                }
            }
        }
        return null;
    }
    
    @Override
    protected void onActivityResult(
            int requestCode,
            int resultCode,
            Intent data) {

        super.onActivityResult(requestCode, resultCode, data);

        if (requestCode != REQUEST_FILES &&
            requestCode != REQUEST_FOLDER &&
            requestCode != REQUEST_SAVE_FILE &&
            requestCode != REQUEST_EXPORT_FOLDER) {
            return;
        }

        if (resultCode != RESULT_OK || data == null) {
            setResult("{\"ok\":false,\"cancelled\":true}");
            return;
        }

        if (requestCode == REQUEST_SAVE_FILE ||
            requestCode == REQUEST_EXPORT_FOLDER) {
            Uri uri = data.getData();

            try {
                JSONObject result = new JSONObject();
                result.put("ok", true);
                result.put("url", uri.toString());

                setResult(result.toString());

            } catch (org.json.JSONException e) {
                e.printStackTrace();
                setResult("{\"ok\":false,\"error\":\"Failed to create JSON result\"}");
            }

            return;
        }

        final NextTaskActivity activity = this;
        final Intent resultIntent = data;

        executor.execute(() -> {
            try {
                if (requestCode == REQUEST_FILES) {
                    processFiles(activity, resultIntent);

                } else if (requestCode == REQUEST_FOLDER) {
                    processFolder(activity, resultIntent);

                }
            } catch (Exception e) {
                setError(e.toString());
            }
        });
    }

    private static synchronized void setResult(String result) {
        pendingResult = result;
    }

    private static synchronized void setError(String error) {
        try {
            JSONObject obj = new JSONObject();
            obj.put("ok", false);
            obj.put("error", error);
            pendingResult = obj.toString();
        } catch (Exception ignored) {
        }
    }

    public static synchronized boolean hasPendingResult() {
        return pendingResult != null;
    }

    public static synchronized String consumePendingResult() {
        String result = pendingResult;
        pendingResult = null;
        return result;
    }

    public static synchronized void clearPendingResult() {
        pendingResult = null;
    }

    private static File createImportDirectory(
            NextTaskActivity activity,
            String name) {

        File dir = new File(
            activity.getFilesDir(),
            "imports/" + name + "_" + System.currentTimeMillis()
        );

        dir.mkdirs();
        return dir;
    }

    private static String safeName(String name) {
        if (name == null || name.isEmpty()) {
            name = "unnamed";
        }

        return name.replaceAll("[\\\\/:*?\"<>|]", "_");
    }

    private static String getDisplayName(
            NextTaskActivity activity,
            Uri uri) {

        try (Cursor cursor = activity.getContentResolver().query(
                uri,
                null,
                null,
                null,
                null)) {

            if (cursor != null &&
                cursor.moveToFirst()) {

                int index = cursor.getColumnIndex(
                    OpenableColumns.DISPLAY_NAME
                );

                if (index >= 0) {
                    return safeName(cursor.getString(index));
                }
            }
        } catch (Exception ignored) {
        }

        return "unnamed";
    }

    private static File copyFile(
            NextTaskActivity activity,
            Uri uri,
            File destination) throws Exception {

        try (
            InputStream input =
                activity.getContentResolver().openInputStream(uri);

            FileOutputStream output =
                new FileOutputStream(destination)
        ) {
            if (input == null) {
                throw new Exception("Cannot open: " + uri);
            }

            byte[] buffer = new byte[8192];
            int count;

            while ((count = input.read(buffer)) != -1) {
                output.write(buffer, 0, count);
            }
        }

        return destination;
    }

    private static void processFiles(
            NextTaskActivity activity,
            Intent data) throws Exception {

        File outputDir = createImportDirectory(activity, "files");

        ArrayList<Uri> uris = new ArrayList<>();

        ClipData clip = data.getClipData();

        if (clip != null) {
            for (int i = 0; i < clip.getItemCount(); i++) {
                uris.add(clip.getItemAt(i).getUri());
            }
        } else if (data.getData() != null) {
            uris.add(data.getData());
        }

        JSONArray paths = new JSONArray();

        for (Uri uri : uris) {
            String name = getDisplayName(activity, uri);

            File destination = new File(outputDir, name);

            // Avoid overwriting files with identical names.
            int counter = 1;
            while (destination.exists()) {
                destination = new File(
                    outputDir,
                    counter++ + "_" + name
                );
            }

            copyFile(activity, uri, destination);
            paths.put(destination.getAbsolutePath());
        }

        JSONObject result = new JSONObject();
        result.put("ok", true);
        result.put("kind", "files");
        result.put("paths", paths);

        setResult(result.toString());
    }

    private static void processFolder(
            NextTaskActivity activity,
            Intent data) throws Exception {

        Uri treeUri = data.getData();

        int flags = data.getFlags() &
            (Intent.FLAG_GRANT_READ_URI_PERMISSION |
             Intent.FLAG_GRANT_WRITE_URI_PERMISSION);

        try {
            activity.getContentResolver()
                .takePersistableUriPermission(treeUri, flags);
        } catch (Exception ignored) {
        }

        String rootId =
            DocumentsContract.getTreeDocumentId(treeUri);

        Uri rootUri =
            DocumentsContract.buildDocumentUriUsingTree(
                treeUri, rootId
            );

        String rootName = getDisplayName(activity, rootUri);

        File outputDir = createImportDirectory(activity, rootName);

        copyDirectory(activity, treeUri, rootId, outputDir);

        JSONObject result = new JSONObject();
        result.put("ok", true);
        result.put("kind", "folder");
        result.put("path", outputDir.getAbsolutePath());

        setResult(result.toString());
    }

    public static void writeToUri(
            String uriString,
            String base64Data) throws Exception {

        if (instance == null) {
            throw new Exception("Activity unavailable");
        }

        Uri uri = Uri.parse(uriString);

        byte[] data = android.util.Base64.decode(
            base64Data,
            android.util.Base64.DEFAULT
        );

        try (
            java.io.OutputStream output =
                instance.getContentResolver().openOutputStream(uri, "wt")
        ) {
            if (output == null) {
                throw new Exception("Cannot open destination");
            }

            output.write(data);
            output.flush();
        }
    }

    private static void copyDirectory(
            NextTaskActivity activity,
            Uri treeUri,
            String parentId,
            File destination) throws Exception {

        Uri childrenUri =
            DocumentsContract.buildChildDocumentsUriUsingTree(
                treeUri, parentId
            );

        String[] projection = {
            DocumentsContract.Document.COLUMN_DOCUMENT_ID,
            DocumentsContract.Document.COLUMN_DISPLAY_NAME,
            DocumentsContract.Document.COLUMN_MIME_TYPE
        };

        try (Cursor cursor = activity.getContentResolver().query(
                childrenUri,
                projection,
                null,
                null,
                null)) {

            if (cursor == null) {
                throw new Exception("Cannot list folder contents");
            }

            while (cursor.moveToNext()) {

                String id = cursor.getString(0);
                String name = safeName(cursor.getString(1));
                String mime = cursor.getString(2);

                File child = new File(destination, name);

                Uri childUri =
                    DocumentsContract.buildDocumentUriUsingTree(
                        treeUri, id
                    );

                if (DocumentsContract.Document.MIME_TYPE_DIR.equals(mime)) {

                    child.mkdirs();

                    copyDirectory(
                        activity,
                        treeUri,
                        id,
                        child
                    );

                } else {

                    // Prevent overwriting duplicate filenames.
                    int counter = 1;

                    while (child.exists()) {
                        child = new File(
                            destination,
                            counter++ + "_" + name
                        );
                    }

                    copyFile(activity, childUri, child);
                }
            }
        }
    }
}
