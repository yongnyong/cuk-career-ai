export const applicationLabels = {
  name: "아이템명", overview: "아이템 개요", problem: "문제 인식(Problem)",
  solution: "실현 가능성(Solution)", growth: "성장전략", team: "팀 구성(Team)",
  team_name: "팀명", startup_status: "창업여부", sector: "아이템 분야", representative: "대표자 성명",
  department: "학과(부)", phone: "휴대전화", email: "E-mail", members: "참가자 명단", images: "이미지·설계도 설명",
} as const;
export type ApplicationFieldId = keyof typeof applicationLabels;
export const applicationHints: Record<ApplicationFieldId, string> = {
  name: "아이템을 한 줄로 소개해 주세요.",
  overview: "누가 어떤 상황에서 쓰는지, 핵심 기능과 제공할 혜택을 알려주세요.",
  problem: "고객의 불편과 기존 해결 방식의 한계는 무엇인가요? 확인한 피드백이 있으면 함께 적어주세요.",
  solution: "현재 결과물, 앞으로 구현할 기능, 최종 산출물과 일정을 알려주세요.",
  growth: "수익을 얻을 방식과 첫 고객에게 알릴 방법은 무엇인가요? 미검증 내용은 가설로 적어주세요.",
  team: "팀원별 역할과 실제 보유 역량·경험은 무엇인가요?",
  team_name: "팀명을 입력해 주세요.", startup_status: "창업자 / 예비창업자 중 현재 상태를 적어주세요.",
  sector: "반도체 / AI·모빌리티 / 바이오 / 신재생에너지 / 양자 / 디지털전환 / 기타",
  representative: "대표자 성명은 파일에서 직접 작성할 수도 있어요.", department: "대표자 학과(부)를 적어주세요.",
  phone: "연락처는 파일에서 직접 작성할 수 있어요.", email: "이메일은 파일에서 직접 작성할 수 있어요.",
  members: "성명·학과·학번·학적상태·연락처·이메일은 파일에서 직접 작성할 수 있어요.",
  images: "왼쪽 이미지의 제목을 적고 실제 이미지는 내려받은 HWP에 직접 삽입해 주세요.",
};
