import { useEffect, useState } from "react";

export interface Resource<T> {
  data: T | null;
  loading: boolean;
  error: string | null;
}

function errorDetail(body: unknown): string | null {
  if (!body || typeof body !== "object" || !("detail" in body)) return null;
  const detail = body.detail;
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) return detail.map((item) => item?.msg ?? "参数无效").join("; ");
  return null;
}

export async function submitLocal(path: string, body: object): Promise<string> {
  return (await postLocal<{message: string}>(path, body)).message;
}

export async function postLocal<T>(path: string, body: object): Promise<T> {
  const result = await fetch("/api/v1/" + path, {
    method: "POST", headers: {"Content-Type": "application/json", "X-TraderBridge-Action": "confirm"},
    body: JSON.stringify(body), redirect: "error",
  });
  const data = await result.json();
  if (!result.ok) throw new Error(errorDetail(data) ?? "操作未完成，请刷新后重试");
  return data;
}

export function useApiResource<T>(path: string | null, refreshKey: number): Resource<T> {
  const [resource, setResource] = useState<Resource<T>>({
    data: null,
    loading: path !== null,
    error: null,
  });

  useEffect(() => {
    const loading = path !== null;
    setResource(previous => previous.loading === loading && previous.data === null && previous.error === null
      ? previous : { data: null, loading, error: null });
    if (!loading) return;
    const requestPath = path;
    const controller = new AbortController();
    let active = true;
    const timeout = window.setTimeout(() => {
      controller.abort();
      if (active) setResource({ data: null, loading: false, error: "请求超时，请重试" });
    }, 90000);

    async function load() {
      try {
        const response = await fetch(requestPath, {
          signal: controller.signal,
          cache: "no-store",
          headers: { Accept: "application/json" },
        });
        let body: unknown;
        try {
          body = await response.json();
        } catch {
          throw new Error(response.ok ? "服务响应格式错误" : `服务暂不可用 (${response.status})`);
        }
        if (!response.ok) throw new Error(errorDetail(body) ?? `请求失败 (${response.status})`);
        if (active) setResource({ data: body as T, loading: false, error: null });
      } catch (error) {
        if (active && !controller.signal.aborted) {
          setResource({
            data: null,
            loading: false,
            error: error instanceof Error ? error.message : "暂时无法获取数据",
          });
        }
      } finally {
        window.clearTimeout(timeout);
      }
    }

    void load();
    return () => {
      active = false;
      window.clearTimeout(timeout);
      controller.abort();
    };
  }, [path, refreshKey]);

  return resource;
}
