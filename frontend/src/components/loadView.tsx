import { useEffect, useState, type ComponentType } from "react";
import { LoadingBlock } from "./Shared";

// Route data effects should start as soon as the module is ready, without
// waiting for a Suspense fallback's minimum display time. PageBoundary handles errors.
export function loadView<P extends object>(load: () => Promise<{default: ComponentType<P>}>) {
  // Cache only the module, never responses or component state.
  let loaded: {View: ComponentType<P>} | undefined;
  return function AsyncView(props: P) {
    const [result, setResult] = useState<{View: ComponentType<P>} | {error: unknown} | undefined>(loaded);
    useEffect(() => {
      if (result) return;
      let active = true;
      load().then(
        module => {
          loaded = {View: module.default};
          if (active) setResult(loaded);
        },
        error => { if (active) setResult({error}); },
      );
      return () => { active = false; };
    }, []);
    if (!result) return <LoadingBlock rows={5}/>;
    if ("error" in result) throw result.error;
    return <result.View {...props}/>;
  };
}
