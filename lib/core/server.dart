import 'dart:async';
import 'dart:convert';

import 'package:firebase_auth/firebase_auth.dart';
import 'package:flutter/foundation.dart';
import 'package:http/http.dart' as http;
import 'package:http_parser/http_parser.dart';

import '../config.dart';
import 'errors.dart';

bool get hasServer => AppConfig.serverUrl.isNotEmpty;

/// Sent with every call. The recipe app puts the chosen book here (X-Book).
final serverHeaders = <String, String>{};

/// [call] with the headers as they were in [headers], whatever is chosen now:
/// an undo goes to the book the change was made in.
Future<T> withHeaders<T>(Map<String, String> headers, Future<T> Function() call) =>
    runZoned(call, zoneValues: {#serverHeaders: headers});

/// Calls the home server with the signed-in user's Firebase ID token, which
/// the server checks on every route. Every call has a timeout. Returns the
/// decoded JSON (a map or a list), or null for an empty answer.
Future<dynamic> server(
  String method,
  String path, [
  Object? body,
  Duration timeout = const Duration(seconds: 30),
]) async {
  final req = http.Request(method, Uri.parse('${AppConfig.serverUrl}$path'))
    ..headers['Content-Type'] = 'application/json';
  if (body != null) req.body = jsonEncode(body);
  return _send(req, timeout: timeout);
}

/// A GET read in [lang] ('he' = the Hebrew master copy), whatever the app's language.
Future<dynamic> serverIn(String lang, String path) =>
    _send(http.Request('GET', Uri.parse('${AppConfig.serverUrl}$path')),
        timeout: const Duration(seconds: 30), lang: lang);

/// Reading a photo, a PDF or a cooking video takes the server up to two minutes.
const slowCall = Duration(seconds: 150);

/// A multipart upload (photos, PDFs): [files] by field name, as bytes with
/// their file name; [fields] as plain form values.
Future<dynamic> serverUpload(
  String method,
  String path, {
  required Map<String, (List<int>, String)> files,
  Map<String, String> fields = const {},
}) async {
  final req = http.MultipartRequest(method, Uri.parse('${AppConfig.serverUrl}$path'))
    ..fields.addAll(fields);
  for (final MapEntry(key: field, value: (bytes, name)) in files.entries) {
    // The server takes a file only when it says it is an image or a PDF.
    req.files.add(http.MultipartFile.fromBytes(field, bytes,
        filename: name, contentType: MediaType.parse(mimeOf(name))));
  }
  return _send(req, timeout: slowCall);
}

/// By extension; a photo the server can't name stays generic and is refused there.
String mimeOf(String fileName) => switch (fileName.split('.').last.toLowerCase()) {
      'jpg' || 'jpeg' => 'image/jpeg',
      'png' => 'image/png',
      'webp' => 'image/webp',
      'heic' => 'image/heic',
      'gif' => 'image/gif',
      'pdf' => 'application/pdf',
      _ => 'application/octet-stream',
    };

/// Tests answer the calls here: there is no Firebase, and no server.
@visibleForTesting
Future<dynamic> Function(http.BaseRequest)? fakeServer;

Future<dynamic> _send(http.BaseRequest req, {required Duration timeout, String? lang}) async {
  if (fakeServer case final fake?) {
    return fake(req..headers.addAll(Zone.current[#serverHeaders] as Map<String, String>? ?? serverHeaders));
  }
  // Refreshing the token is a call to Google too: it gets a deadline like any other.
  final token = await FirebaseAuth.instance.currentUser
      ?.getIdToken()
      .timeout(const Duration(seconds: 20));
  req.headers.addAll(Zone.current[#serverHeaders] as Map<String, String>? ?? serverHeaders);
  if (lang != null) lang == 'he' ? req.headers.remove('X-Lang') : req.headers['X-Lang'] = lang;
  if (token != null) req.headers['Authorization'] = 'Bearer $token';
  final http.Response res;
  try {
    res = await http.Response.fromStream(await req.send().timeout(timeout));
  } on http.ClientException {
    throw Errors.noConnection; // the web's (and a refused socket's) failure
  }
  if (res.statusCode >= 400) {
    // The recipe server answers {"error": code, "message": Hebrew}.
    var message = '';
    try {
      final j = jsonDecode(utf8.decode(res.bodyBytes));
      if (j is Map && j['message'] is String) message = j['message'] as String;
    } catch (_) {}
    throw ServerException(res.statusCode, message);
  }
  if (res.headers['content-type']?.startsWith('image/') ?? false) return res.bodyBytes; // a preview
  return res.bodyBytes.isEmpty ? null : jsonDecode(utf8.decode(res.bodyBytes));
}
