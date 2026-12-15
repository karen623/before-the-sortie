// 從去背好的立繪裁出正方形頭像（只能在 macOS 執行，用系統內建的 Vision，不需要裝任何套件）。
// 以「整顆頭（臉＋頭髮）」為中心：Vision 找臉，再用透明度找出頭髮的範圍，讓頭在框裡置中。
// 用法：swift tools/face.swift web/img/characters/<id>.png web/img/characters/<id>-face.png
// tools/portrait.swift 去背完會自動呼叫這支。
import Vision
import AppKit

let args = CommandLine.arguments
guard args.count == 3, let img = NSImage(contentsOfFile: args[1]),
      let cg = img.cgImage(forProposedRect: nil, context: nil, hints: nil) else { print("讀不到圖"); exit(1) }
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
  print("（沒找到臉，用估的）", terminator: " ")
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
let chin = face.maxY
// 3. 頭的中心：頭髮外框和臉各占一半；上下以頭頂到下巴的中間為準，稍微往下留一點脖子
let cx = multi ? face.midX : (Double(hx0 + hx1) / 2 + face.midX) / 2
let headH = chin - Double(top)
// 雙人圖（兩張臉的聯集）：以兩張臉的總寬度為準，不然會縮得太小
let multi = boxes.count > 1
let side = multi ? max(headH * 1.6, fw * 1.5) : max(headH * 1.5, Double(hx1 - hx0) * 1.15, fw * 2.4)
let cy = Double(top) + headH / 2 + side * 0.06
// 4. 裁正方形（超出原圖的部分留透明，不為了貼邊而偏移），縮成 256
let out = 256
let oc = CGContext(data: nil, width: out, height: out, bitsPerComponent: 8, bytesPerRow: out * 4,
                   space: CGColorSpaceCreateDeviceRGB(), bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue)!
oc.interpolationQuality = .high
let s = Double(out) / side
// CGContext 的 y 從下往上：把原圖放到讓 (cx, cy) 落在中心
oc.draw(cg, in: CGRect(x: Double(out) / 2 - cx * s, y: Double(out) / 2 - (Double(H) - cy) * s, width: Double(W) * s, height: Double(H) * s))
let rep = NSBitmapImageRep(cgImage: oc.makeImage()!)
try! rep.representation(using: .png, properties: [:])!.write(to: URL(fileURLWithPath: args[2]))
print(String(format: "臉 %.0f,%.0f 寬%.0f｜頭 x %d–%d 頂 %d｜中心 %.0f,%.0f 邊長 %.0f", face.midX, face.midY, fw, hx0, hx1, top, cx, cy, side))
