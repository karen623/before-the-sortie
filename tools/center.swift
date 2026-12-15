// 量去背立繪裡「頭」的水平位置（占圖寬的比例，0 = 最左、1 = 最右），給遊戲畫面把頭置中用。
// 和 tools/face.swift 用同一套方法：Vision 找臉，再用透明度找出頭髮的範圍；雙人圖取兩張臉的中間。
// 用法：swift tools/center.swift web/img/characters/hange.png web/img/characters/levi.png ...
// 輸出每行「檔名 比例」，結果寫進 data/art.json 的 portrait_center。
import Vision
import AppKit

for path in CommandLine.arguments.dropFirst() {
guard let img = NSImage(contentsOfFile: path),
      let cg = img.cgImage(forProposedRect: nil, context: nil, hints: nil) else { print(path, "讀不到圖"); continue }
let W = cg.width, H = cg.height
var px = [UInt8](repeating: 0, count: W * H * 4)
let ctx = CGContext(data: &px, width: W, height: H, bitsPerComponent: 8, bytesPerRow: W * 4,
                    space: CGColorSpaceCreateDeviceRGB(), bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue)!
ctx.draw(cg, in: CGRect(x: 0, y: 0, width: W, height: H))
func alpha(_ x: Int, _ y: Int) -> UInt8 { px[(y * W + x) * 4 + 3] }   // y 從上往下

// 1. 找臉（上下翻成從上往下的座標）；兩張差不多大的臉（雙人圖）就取兩張臉的聯集
let req = VNDetectFaceRectanglesRequest()
try? VNImageRequestHandler(cgImage: cg).perform([req])
var boxes = (req.results ?? []).map { r -> CGRect in
  let b = r.boundingBox
  return CGRect(x: b.minX * Double(W), y: (1 - b.maxY) * Double(H), width: b.width * Double(W), height: b.height * Double(H))
}
var face: CGRect
if let big = boxes.max(by: { $0.width < $1.width }) {
  boxes = boxes.filter { $0.width > big.width * 0.6 }
  face = boxes.dropFirst().reduce(boxes[0]) { $0.union($1) }
} else {
  // 找不到臉：從身體最上緣往下估一顆頭（頭寬約為立繪寬的 1/3）
  var top = 0
  outer: for y in 0..<H { for x in stride(from: 0, to: W, by: 2) where alpha(x, y) > 40 { top = y; break outer } }
  var xs: [Int] = []
  for y in top..<min(H, top + H / 12) { for x in stride(from: 0, to: W, by: 2) where alpha(x, y) > 40 { xs.append(x) } }
  let mid = Double(xs.sorted()[xs.count / 2])
  let fw = Double(W) / 4.2
  face = CGRect(x: mid - fw / 2, y: Double(top) + fw * 0.55, width: fw, height: fw * 1.05)
}
let fw = face.width
// 2. 在臉附近找頭髮：臉的左右各延伸 0.7 個臉寬、從圖頂到下巴
let x0 = max(0, Int(face.minX - fw * 0.7)), x1 = min(W - 1, Int(face.maxX + fw * 0.7))
var top = Int(face.minY)
for y in stride(from: Int(face.minY), through: 0, by: -1) {
  var hit = false
  for x in stride(from: x0, through: x1, by: 2) where alpha(x, y) > 40 { hit = true; break }
  if hit { top = y } else if Int(face.minY) - y > 8 { break }
}
var hx0 = Int(face.minX), hx1 = Int(face.maxX)
for y in top...Int(face.midY) {
  for x in stride(from: x0, through: x1, by: 2) where alpha(x, y) > 40 { hx0 = min(hx0, x); hx1 = max(hx1, x) }
}
// 3. 頭的中心：頭髮外框和臉各占一半
let multi = boxes.count > 1
let cx = multi ? face.midX : (Double(hx0 + hx1) / 2 + face.midX) / 2
print((path as NSString).lastPathComponent, String(format: "%.3f", cx / Double(W)))
}
