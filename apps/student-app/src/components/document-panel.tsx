import { createElement, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useFocusEffect, useRouter } from "expo-router";
import { ActivityIndicator, Platform, Pressable, View, useWindowDimensions } from "react-native";
import * as DocumentPicker from "expo-document-picker";
import { CourseChoices, CoursePicker, LibraryBack, LibraryHeader, LibrarySearch } from "./course-picker";
import { Action, Card, Icon, IconButton, Label, Pill, Sheet, Text } from "./ui";
import { C } from "../theme/tokens";
import { sampleDocs } from "../data/demo";
import { useAuth } from "../lib/auth";
import { ApiError, uploadFile, type Course, type Document } from "../lib/api";
import { courseApi, courseErrorMessage } from "../lib/courses";
import {
  documentApi,
  documentErrorMessage,
  documentTypes,
  openNativeDocument,
  saveDocumentBlob,
  validateDocumentAsset,
} from "../lib/documents";
import { recordLearningOpen } from "../lib/learning";
import { loadWithTimeout } from "../lib/load";
import { normalizeSearchText } from "../lib/search";

type Preview = { document: Document; url: string };

function formatSize(bytes: number) {
  return bytes < 1024 * 1024
    ? Math.ceil(bytes / 1024) + " KB"
    : (bytes / 1024 / 1024).toFixed(2) + " MB";
}

function FileBadge({ name, compact }: { name: string; compact: boolean }) {
  const extension = name.split(".").pop()?.toUpperCase();
  const [backgroundColor, color] = extension === "PDF" ? [C.softPeach, "#A83B2C"]
    : extension === "PPTX" ? [C.softYellow, "#835209"] : [C.lavender, C.deep];
  return (
    <View style={{
      width: compact ? 44 : 52, height: compact ? 52 : 60, borderRadius: 12, backgroundColor,
      alignItems: "center", justifyContent: "center", gap: 2,
    }}>
      <Icon name="file-text" size={compact ? 20 : 23} color={color} />
      <Text style={{ color, fontSize: compact ? 10 : 11, fontWeight: "800" }}>{extension}</Text>
    </View>
  );
}

export function DocumentPanel({
  courseId, disabled = false, openId, onOpenHandled, embedded = false, courseTitle, onCountChange, onRead,
}: {
  embedded?: boolean;
  courseTitle?: string;
  onCountChange?: (count: number | undefined) => void;
  onRead?: () => void;
  courseId?: string;
  disabled?: boolean;
  openId?: string;
  onOpenHandled?: () => void;
}) {
  const { token, demo } = useAuth();
  const router = useRouter();
  const { width } = useWindowDimensions();
  const [searchOpen, setSearchOpen] = useState(false);
  const [menu, setMenu] = useState<Document | null>(null);
  const [documents, setDocuments] = useState<Document[]>([]);
  const [query, setQuery] = useState("");
  const [filter, setFilter] = useState<string>();
  const [courses, setCourses] = useState<Course[]>([]);
  const [coursesLoading, setCoursesLoading] = useState(false);
  const [coursesError, setCoursesError] = useState("");
  const [pickingCourse, setPickingCourse] = useState(false);
  const [loading, setLoading] = useState(!demo);
  const [loadError, setLoadError] = useState("");
  const [actionError, setActionError] = useState("");
  const [historyError, setHistoryError] = useState("");
  const [failedOpen, setFailedOpen] = useState<{ document: Document; download: boolean } | null>(null);
  const [notice, setNotice] = useState("");
  const [selected, setSelected] = useState<DocumentPicker.DocumentPickerAsset | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [pendingDelete, setPendingDelete] = useState<Document | null>(null);
  const [preview, setPreview] = useState<Preview | null>(null);
  const handledOpen = useRef<string | null>(null);
  const operation = useRef<string | null>(null);
  const pendingLoad = useRef<AbortController | null>(null);
  const pendingCourses = useRef<AbortController | null>(null);
  const pendingFile = useRef<AbortController | null>(null);
  const downloads = useRef<(() => void)[]>([]);
  const mounted = useRef(true);
  const scope = useMemo(() => ({ token, courseId, demo }), [token, courseId, demo]);
  const currentScope = useRef(scope);
  currentScope.current = scope;
  const selectedCourse = courseId ?? filter;
  const names = useMemo(() => new Map(courses.map((course) => [course.id, course.title])), [courses]);
  const filterName = courseTitle ?? (selectedCourse ? names.get(selectedCourse) ?? "Môn học đã chọn" : "Thư viện chung");

  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
      pendingLoad.current?.abort();
      pendingCourses.current?.abort();
      pendingFile.current?.abort();
      downloads.current.forEach((cleanup) => cleanup());
    };
  }, []);

  useEffect(() => {
    pendingFile.current?.abort();
    pendingCourses.current?.abort();
    downloads.current.forEach((cleanup) => cleanup());
    downloads.current = [];
    setDocuments([]);
    setCourses([]);
    setCoursesLoading(false);
    setCoursesError("");
    setPickingCourse(false);
    setFilter(undefined);
    setQuery("");
    setSearchOpen(false);
    setMenu(null);
    setSelected(null);
    setPendingDelete(null);
    setPreview(null);
    setLoadError("");
    setActionError("");
    setHistoryError("");
    setFailedOpen(null);
    setNotice("");
    setBusy(null);
    operation.current = null;
  }, [token, courseId, demo]);

  useEffect(() => {
    return () => { if (preview) URL.revokeObjectURL(preview.url); };
  }, [preview]);

  const refresh = useCallback(() => {
    pendingLoad.current?.abort();
    if (demo || !token) {
      setLoading(false);
      return;
    }
    const controller = new AbortController();
    pendingLoad.current = controller;
    setLoading(true);
    setLoadError("");
    loadWithTimeout((signal) => documentApi.list(token, selectedCourse, signal), controller.signal)
      .then((data) => { if (!controller.signal.aborted) setDocuments(data); })
      .catch((err: unknown) => {
        if (controller.signal.aborted) return;
        setLoadError(documentErrorMessage(err));
        if (err instanceof ApiError && [401, 403, 404].includes(err.status)) setDocuments([]);
      })
      .finally(() => {
        if (!controller.signal.aborted) {
          pendingLoad.current = null;
          setLoading(false);
        }
      });
  }, [token, selectedCourse, demo]);

  const refreshCourses = useCallback(() => {
    pendingCourses.current?.abort();
    if (!token || demo) return;

    const controller = new AbortController();
    pendingCourses.current = controller;
    setCoursesLoading(true);
    setCoursesError("");
    loadWithTimeout((signal) => courseApi.list(token, signal), controller.signal)
      .then((data) => { if (!controller.signal.aborted) setCourses(data); })
      .catch((err: unknown) => { if (!controller.signal.aborted) setCoursesError(courseErrorMessage(err)); })
      .finally(() => { if (!controller.signal.aborted) setCoursesLoading(false); });
  }, [token, demo]);

  useFocusEffect(useCallback(() => {
    refresh();
    return () => {
      pendingLoad.current?.abort();
      pendingFile.current?.abort();
    };
  }, [refresh]));

  useFocusEffect(useCallback(() => {
    if (!embedded) refreshCourses();
    return () => pendingCourses.current?.abort();
  }, [refreshCourses, embedded]));

  useEffect(() => {
    if (!loading) onCountChange?.(loadError || demo ? undefined : documents.length);
  }, [loading, loadError, demo, documents.length, onCountChange]);

  useEffect(() => {
    if (preview) onRead?.();
  }, [preview, onRead]);

  const isCurrent = useCallback(() => {
    return mounted.current && currentScope.current === scope;
  }, [scope]);

  const begin = useCallback((name: string) => {
    if (disabled || operation.current) return false;
    operation.current = name;
    setBusy(name);
    setActionError("");
    setFailedOpen(null);
    setNotice("");
    return true;
  }, [disabled]);

  const finish = useCallback(() => {
    if (isCurrent()) {
      operation.current = null;
      setBusy(null);
    }
  }, [isCurrent]);

  async function pick() {
    if (!begin("pick")) return;
    try {
      // Android grants access to the content URI; Expo Go's picker cache is outside the file scope.
      const result = await DocumentPicker.getDocumentAsync({ type: documentTypes, copyToCacheDirectory: Platform.OS !== "android" });
      if (result.canceled || !isCurrent()) return;
      const asset = result.assets[0];
      const invalid = validateDocumentAsset(asset);
      if (invalid) {
        setActionError(invalid);
        return;
      }
      setSelected(asset);
    } catch (err) {
      if (isCurrent()) setActionError(documentErrorMessage(err));
    } finally {
      finish();
    }
  }

  async function upload() {
    if (!token || !selected || !begin("upload")) return;
    try {
      const created = await uploadFile(token, selected, selectedCourse);
      if (!isCurrent()) return;
      setDocuments((old) => [created, ...old.filter((doc) => doc.id !== created.id)]);
      setSelected(null);
      setNotice("Đã tải lên tài liệu.");
      refresh();
    } catch (err) {
      if (isCurrent()) setActionError(documentErrorMessage(err));
    } finally {
      finish();
    }
  }

  const open = useCallback(async (document: Document, download = false) => {
    if (!token || !begin(`file:${document.id}`)) return;
    setHistoryError("");
    const controller = new AbortController();
    pendingFile.current = controller;
    try {
      if (Platform.OS !== "web") {
        await openNativeDocument(document, token, controller.signal);
        if (!isCurrent() || controller.signal.aborted) return;
        setNotice("Tệp đã sẵn sàng để mở hoặc lưu qua ứng dụng phù hợp.");
      } else {
        const blob = await loadWithTimeout((signal) => documentApi.download(document.id, token, signal), controller.signal);
        if (!isCurrent() || controller.signal.aborted) return;
        if (download || document.media_type !== "application/pdf") {
          downloads.current.push(saveDocumentBlob(blob, document.original_name));
          setNotice("Đã gửi tệp tới trình tải xuống của trình duyệt.");
        } else {
          setPreview({ document, url: URL.createObjectURL(blob) });
        }
        if (download && document.media_type === "application/pdf") return;
      }
      void recordLearningOpen("document", document.id, token).catch(() => {
        if (isCurrent()) setHistoryError("Chưa lưu được mục Tiếp tục học.");
      });
    } catch (err) {
      if (isCurrent() && !controller.signal.aborted) {
        setActionError(documentErrorMessage(err));
        if (!(err instanceof ApiError && [401, 403, 404].includes(err.status))) {
          setFailedOpen({ document, download });
        }
      }
    } finally {
      finish();
    }
  }, [token, begin, finish, isCurrent]);

  useFocusEffect(useCallback(() => {
    if (!openId) {
      handledOpen.current = null;
      return;
    }
    if (!token || demo || disabled || busy || loading || pendingLoad.current || loadError || handledOpen.current === openId) return;

    handledOpen.current = openId;
    onOpenHandled?.();
    const document = documents.find((item) => item.id === openId);
    if (document) void open(document);
    else setActionError("Tài liệu này không còn khả dụng.");
  }, [openId, onOpenHandled, token, demo, disabled, busy, loading, loadError, documents, open]));

  async function remove() {
    if (!token || !pendingDelete || !begin("delete")) return;
    const target = pendingDelete;
    try {
      await documentApi.remove(target.id, token);
      if (!isCurrent()) return;
      setDocuments((old) => old.filter((doc) => doc.id !== target.id));
      if (preview?.document.id === target.id) setPreview(null);
      setPendingDelete(null);
      setNotice("Đã xóa tài liệu.");
      refresh();
    } catch (err) {
      if (isCurrent()) setActionError(documentErrorMessage(err));
    } finally {
      finish();
    }
  }

  function chooseCourse(value: string) {
    const nextFilter = value === "all" ? undefined : value;
    setPickingCourse(false);
    if (nextFilter === filter) return;
    pendingLoad.current?.abort();
    setFilter(nextFilter);
    setDocuments([]);
    setLoadError("");
    setLoading(true);
    setActionError("");
    setFailedOpen(null);
    setPreview(null);
    setNotice("");
  }

  const locked = disabled || busy !== null;
  const items = demo ? (courseId ? [] : sampleDocs) : documents;
  const search = normalizeSearchText(query);
  const visible = search ? items.filter((doc) => normalizeSearchText(doc.original_name).includes(search)) : items;

  const compact = width < 640;
  const wide = width >= 1160;
  const gap = embedded ? 10 : compact ? 15 : 20;
  const choices = { courses, loading: coursesLoading, error: coursesError, onRetry: refreshCourses, onSelect: chooseCourse };
  const isWeb = Platform.OS === "web";
  const cancelUpload = () => {
    if (operation.current) return;
    if (pickingCourse) setPickingCourse(false);
    else { setSelected(null); setActionError(""); }
  };
  const closeMenu = () => {
    if (!operation.current) { setMenu(null); setPendingDelete(null); setActionError(""); }
  };
  function ask(document: Document, practice = false) {
    router.push({
      pathname: "/tutor",
      params: { document_id: document.id, ...(practice ? { mode: "practice" } : {}) },
    });
  }
  function read(document: Document, download = false) {
    setMenu(null);
    if (embedded && courseId && isWeb && document.media_type === "application/pdf" && !download) {
      router.push({ pathname: "/documents", params: { course_id: courseId, open_id: document.id } });
    } else {
      void open(document, download);
    }
  }
  function documentRow(doc: Document, index: number) {
    const linked = doc.course_id ? names.get(doc.course_id) : "Thư viện chung";
    const action = !isWeb ? "Mở / Lưu tệp" : doc.media_type === "application/pdf" ? "Xem PDF" : "Tải xuống";
    return (
      <View key={doc.id} style={{
        flexDirection: "row", alignItems: "center", gap: compact ? 1 : 9,
        borderTopWidth: index ? 1 : 0, borderColor: C.stroke, paddingVertical: compact ? 12 : 14,
      }}>
        <Pressable accessibilityRole={demo ? undefined : "button"} accessibilityLabel={demo ? doc.original_name : action + " " + doc.original_name}
          onPress={() => read(doc)} disabled={locked || demo}
          style={({ pressed }) => ({
            flex: 1, minWidth: 0, flexDirection: "row", alignItems: "center",
            gap: compact ? 10 : 15, opacity: pressed ? 0.7 : 1,
          })}>
          <FileBadge name={doc.original_name} compact={compact} />
          <View style={{ flex: 1, minWidth: 0, gap: 4 }}>
            <Text numberOfLines={2} style={{ fontWeight: "800", fontSize: compact ? 14 : 16 }}>{doc.original_name}</Text>
            <Text numberOfLines={1} style={{ color: C.muted, fontSize: 13 }}>
              {!embedded && linked ? linked + " · " : ""}{formatSize(doc.size_bytes)}
            </Text>
          </View>
        </Pressable>
        {!demo && <>
          <IconButton name="sparkles" color={C.indigo} outlined label={"Hỏi gia sư về " + doc.original_name}
            onPress={() => ask(doc)} disabled={locked} />
          <IconButton name="ellipsis" label={"Tùy chọn " + doc.original_name} onPress={() => setMenu(doc)} disabled={locked} />
        </>}
      </View>
    );
  }

  return (
    <View style={{ gap }}>
      {!embedded && courseId && !preview && <LibraryBack title="Quay lại môn học"
        onPress={() => router.navigate({ pathname: "/course/[id]", params: { id: courseId } })} />}
      {preview ? (
        <View style={{ flexDirection: "row", alignItems: "center", justifyContent: "space-between", gap: 6, flexWrap: "wrap" }}>
          <LibraryBack title="Tài liệu" label="Đóng PDF" onPress={() => setPreview(null)} />
          <Action title="Hỏi về tệp này" icon="sparkles" compact={compact} onPress={() => ask(preview.document)} disabled={locked} />
        </View>
      ) : (
        <LibraryHeader title="Tài liệu" sub="PDF, DOCX và PPTX của bạn." embedded={embedded}
          search={{ visible: searchOpen, toggle: () => { setSearchOpen(!searchOpen); setQuery(""); } }}
          action={demo ? undefined : {
            title: busy === "pick" ? "Đang chọn..." : "Tải lên", label: embedded ? "Thêm tài liệu" : "Tải lên",
            icon: "upload", disabled: locked || loading, onPress: pick,
          }} />
      )}
      {demo && <Pill tint={C.softYellow}>Tài liệu minh họa · Đăng nhập để quản lý tài liệu thật</Pill>}
      {!preview && (!embedded || searchOpen) && (
        <LibrarySearch placeholder={compact ? "Tìm tài liệu" : "Tìm tài liệu theo tên"} value={query} onChangeText={setQuery}
          filter={courseId || demo ? undefined : {
            title: filter ? filterName : "Tất cả môn", disabled: locked,
            onPress: () => { setPickingCourse(true); refreshCourses(); },
          }} />
      )}
      {!!notice && <Text accessibilityLiveRegion="polite" style={{ color: C.green }}>{notice}</Text>}
      {!!historyError && <Text accessibilityLiveRegion="polite" style={{ color: C.danger }}>{historyError}</Text>}
      {!!actionError && !pendingDelete && !selected && <Text accessibilityRole="alert" style={{ color: C.danger }}>{actionError}</Text>}
      {!!actionError && failedOpen && !pendingDelete && (
        <Action title="Thử tải lại tệp" onPress={() => void open(failedOpen.document, failedOpen.download)} secondary disabled={locked} />
      )}
      {busy?.startsWith("file:") && <Text accessibilityLiveRegion="polite" style={{ color: C.muted }}>Đang tải tệp...</Text>}
      {loading && !demo && <View style={{ gap: 8 }}>
        <ActivityIndicator color={C.indigo} />
        <Text style={{ color: C.muted }}>Đang tải danh sách tài liệu...</Text>
      </View>}
      {!!loadError && !demo && <Card style={{ gap: 10 }}>
        <Text accessibilityRole="alert" style={{ color: C.danger }}>{loadError}</Text>
        <Action title="Thử tải lại tài liệu" onPress={refresh} secondary disabled={locked || loading} />
      </Card>}
      {preview && isWeb ? (
        <View style={{ flexDirection: wide ? "row" : "column", gap, alignItems: "flex-start" }}>
          <Card style={{ gap: 14, ...(wide ? { flex: 1 } : { width: "100%" }) }}>
            <View style={{ flexDirection: "row", gap: 13, alignItems: "center" }}>
              <FileBadge name={preview.document.original_name} compact={compact} />
              <View style={{ flex: 1, minWidth: 0, gap: 4 }}>
                <Text accessibilityRole="header" face="heading" style={{ fontWeight: "800", fontSize: compact ? 19 : 23 }}>
                  {preview.document.original_name}
                </Text>
                <Text style={{ color: C.muted, fontSize: 13 }}>
                  {preview.document.course_id && names.get(preview.document.course_id)
                    ? names.get(preview.document.course_id) + " · " : ""}{formatSize(preview.document.size_bytes)}
                </Text>
              </View>
            </View>
            {createElement("iframe", {
              src: preview.url, title: preview.document.original_name,
              style: { width: "100%", height: compact ? 380 : 510, border: 0, borderRadius: 12 },
            })}
            <Text style={{ color: C.muted, fontSize: 13 }}>Nếu trình duyệt không hiển thị PDF, hãy chọn Tải xuống.</Text>
          </Card>
          <Card style={{ width: wide ? "31%" : "100%", gap: 12 }}>
            <Label>Học cùng tài liệu</Label>
            <Action title="Viết ghi chú" icon="pen-line" secondary disabled={locked}
              onPress={() => router.push({
                pathname: "/notes", params: { compose: "1", ...(preview.document.course_id ? { course_id: preview.document.course_id } : {}) },
              })} />
            <Action title="Tạo câu hỏi" icon="list-checks" secondary onPress={() => ask(preview.document, true)} disabled={locked} />
            <Action title="Tải xuống" icon="download" secondary onPress={() => read(preview.document, true)} disabled={locked} />
          </Card>
        </View>
      ) : (!loading || demo) && !loadError && (
        !visible.length ? (
          <View style={{ paddingVertical: 12 }}>
            <Text style={{ color: C.muted }}>
              {search ? "Không tìm thấy tài liệu phù hợp." : selectedCourse ? "Chưa có tài liệu trong môn học này." : "Chưa có tài liệu nào."}
            </Text>
          </View>
        ) : embedded ? (
          <View>{visible.map(documentRow)}</View>
        ) : (
          <Card style={{ paddingVertical: 4, paddingHorizontal: compact ? 12 : 21 }}>{visible.map(documentRow)}</Card>
        )
      )}
      <CoursePicker visible={pickingCourse && !selected} title="Lọc tài liệu theo môn học"
        {...choices} selectedId={filter ?? "all"} options={[{ id: "all", title: "Tất cả tài liệu" }]}
        onClose={() => setPickingCourse(false)} />
      {selected && !demo && <Sheet title={pickingCourse ? "Chọn nơi lưu" : "Tải lên tài liệu"} onClose={cancelUpload}>
        {pickingCourse ? <>
          <CourseChoices {...choices} selectedId={filter ?? "all"} options={[{ id: "all", title: "Thư viện chung" }]} />
          <Action title="Quay lại" onPress={cancelUpload} secondary />
        </> : <>
          <View style={{ flexDirection: "row", alignItems: "center", padding: 14, gap: 13, borderRadius: 16, backgroundColor: C.paper }}>
            <FileBadge name={selected.name} compact={compact} />
            <View style={{ flex: 1, minWidth: 0 }}>
              <Text style={{ fontWeight: "800" }}>{selected.name}</Text>
              {selected.size != null && <Text style={{ color: C.muted, fontSize: 13 }}>{formatSize(selected.size)}</Text>}
            </View>
          </View>
          <Text style={{ fontWeight: "800" }}>Lưu vào</Text>
          {courseId ? <Text>{filterName}</Text> : (
            <Action title={filterName} icon="book-open" secondary disabled={locked}
              onPress={() => { setPickingCourse(true); refreshCourses(); }} />
          )}
          <Text style={{ color: C.muted, fontSize: 14 }}>Chỉ hỗ trợ PDF, DOCX và PPTX. Tệp sẽ được kiểm tra trước khi lưu.</Text>
          {!!actionError && <Text accessibilityRole="alert" style={{ color: C.danger }}>{actionError}</Text>}
          <View style={{ flexDirection: "row", flexWrap: "wrap", gap: 10 }}>
            <Action title={busy === "upload" ? "Đang tải lên..." : "Tải lên tài liệu"} icon="upload" onPress={upload} disabled={locked} />
            <Action title="Hủy" accessibilityLabel="Bỏ chọn" onPress={cancelUpload} secondary disabled={locked} />
          </View>
        </>}
      </Sheet>}
      {(menu || pendingDelete) && !demo && <Sheet title={pendingDelete ? "Xác nhận xóa tài liệu?" : "Tùy chọn tài liệu"} onClose={closeMenu}>
        <Text style={{ fontWeight: "800" }}>{pendingDelete?.original_name ?? menu?.original_name}</Text>
        {pendingDelete ? <>
          <Text>Tài liệu và tệp lưu trên máy chủ sẽ bị xóa vĩnh viễn. Môn học và ghi chú vẫn được giữ nguyên.</Text>
          {!!actionError && <Text accessibilityRole="alert" style={{ color: C.danger }}>{actionError}</Text>}
          <Action title={busy === "delete" ? "Đang xóa..." : "Xác nhận xóa"} tone="danger" icon="trash-2" onPress={remove} disabled={locked} />
          <Action title="Hủy xóa" onPress={closeMenu} secondary disabled={locked} />
        </> : menu && <>
          {(!isWeb || menu.media_type === "application/pdf") && (
            <Action title={isWeb ? "Xem PDF" : "Mở / Lưu tệp"} icon="file-text" onPress={() => read(menu)} disabled={locked} />
          )}
          {isWeb && <Action title="Tải xuống" icon="download" onPress={() => read(menu, true)} secondary disabled={locked} />}
          <Action title="Xóa tài liệu" icon="trash-2" tone="danger" disabled={locked}
            onPress={() => { setPendingDelete(menu); setMenu(null); setActionError(""); }} />
        </>}
      </Sheet>}
    </View>
  );
}
