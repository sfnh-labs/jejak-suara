import Terbaru from "./Terbaru";

// Read live at request time: the pipeline pushes to Neon on its own schedule,
// and prerendering would also require DATABASE_URL during the build.
export const dynamic = "force-dynamic";
export const metadata = { title: "Terbaru · Jejak Suara" };

export default function TerbaruPage() {
  return <Terbaru active="/terbaru" />;
}
