// 글로벌 창업경진대회 신청서 문항. 이름과 안내 문구는 api/app/assistant/startup_application.py 의 LABELS·GUIDANCE 와 맞춘다
export const applicationLabels = {
  name: "아이템명",
  overview: "아이템 개요",
  problem: "문제 인식(Problem)",
  solution: "실현 가능성(Solution)",
  growth: "성장전략",
  team: "팀 구성(Team)",
  team_name: "팀명",
  startup_status: "창업여부",
  sector: "아이템 분야",
  representative: "대표자 성명",
  department: "학과(부)",
  phone: "휴대전화",
  email: "E-mail",
  members: "참가자 명단",
  images: "이미지·설계도 설명",
} as const;

export type ApplicationFieldId = keyof typeof applicationLabels;

export const applicationHints: Record<ApplicationFieldId, string> = {
  name: "아이템을 한 줄로 설명해 주세요.",
  overview: "누가 어떤 상황에서 쓰며, 핵심 기능과 제공할 혜택은 무엇인가요? 가격은 정해졌을 때만 적어 주세요.",
  problem: "고객이 겪는 불편과 현재 해결 방법의 한계는 무엇인가요? 직접 확인한 피드백이 있으면 알려주세요.",
  solution: "현재 만든 결과물과 앞으로 구현할 기능, 최종 산출물·일정을 알려주세요. 계획과 완료한 일을 구분해 주세요.",
  growth: "수익을 얻을 방식과 첫 고객에게 알릴 방법은 무엇인가요? 아직 검증하지 않았다면 가설이라고 적어 주세요.",
  team: "팀원별 담당 역할과 실제 보유 역량·경험은 무엇인가요?",
  team_name: "팀 이름을 알려주세요.",
  startup_status: "창업자 또는 예비창업자 중 현재 상태를 알려주세요.",
  sector: "반도체, AI·모빌리티, 바이오, 신재생에너지, 양자, 디지털전환, 기타 중 해당 분야를 적어주세요.",
  representative: "대표자 성명을 직접 입력해 주세요.",
  department: "대표자 학과(부)를 알려주세요.",
  phone: "연락처는 내려받은 파일에서 직접 작성할 수 있어요.",
  email: "이메일은 내려받은 파일에서 직접 작성할 수 있어요.",
  members: "팀원별 성명·학과·학번·학적상태를 작성하세요. 연락처 등은 파일에서 직접 작성할 수 있어요.",
  images: "첨부할 이미지·설계도의 제목과 설명을 적어 주세요. 실제 이미지는 내려받은 파일에 삽입하세요.",
};
