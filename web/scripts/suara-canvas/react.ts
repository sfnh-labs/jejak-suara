// The canvas brings its own React and may load it after this script, so it is looked up on use.
const R = () => (window as any).React;
export const useState = (...a: any[]) => R().useState(...a);
export const useEffect = (...a: any[]) => R().useEffect(...a);
export const useLayoutEffect = (...a: any[]) => R().useLayoutEffect(...a);
export const useMemo = (...a: any[]) => R().useMemo(...a);
export const useRef = (...a: any[]) => R().useRef(...a);
export const useCallback = (...a: any[]) => R().useCallback(...a);
export const jsx = (type: any, props: any, key?: any) => R().createElement(type === Fragment ? R().Fragment : type, key === undefined ? props : { ...props, key });
export const jsxs = (type: any, { children, ...props }: any, key?: any) => R().createElement(type === Fragment ? R().Fragment : type, key === undefined ? props : { ...props, key }, ...children);
export const Fragment = "fragment";
/** Only for code the canvas never reaches. */
export const cache = <F,>(f: F): F => f;
