import { useParams } from "react-router";
import ScheduleEditor from "../../features/schedule/ScheduleEditor.jsx";

export default function ScheduleEditorPage() {
  const { uuid } = useParams();
  return <ScheduleEditor key={uuid} uuid={uuid} />;
}
