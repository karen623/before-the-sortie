// 把角色圖做成遊戲用的立繪與頭像（只能在 macOS 14 以上執行，用系統內建的 Vision，不需要裝任何套件）。
// 1. 去背：Vision 找出人物，背景變透明 → web/img/characters/<id>.png（右邊的大張立繪）
// 2. 頭像：Vision 找到臉，裁成正方形 → web/img/characters/<id>-face.png（頭像列、對話紀錄）
// 用法：swift tools/portrait.swift 原圖 角色id
import AppKit
import CoreImage
import Vision

let args = CommandLine.arguments
guard args.count == 3 else { print("用法：swift tools/portrait.swift 原圖 角色id"); exit(1) }
let src = URL(fileURLWithPath: args[1]), id = args[2]
let out = URL(fileURLWithPath: "web/img/characters")
guard let input = CIImage(contentsOf: src) else { print("讀不到圖片：\(src.path)"); exit(1) }
let ctx = CIContext()
let handler = VNImageRequestHandler(ciImage: input)

func save(_ image: CIImage, _ name: String) {
    let url = out.appendingPathComponent(name)
    try! ctx.writePNGRepresentation(of: image, to: url, format: .RGBA8, colorSpace: CGColorSpace(name: CGColorSpace.sRGB)!)
    print("✅ \(url.path)（\(Int(image.extent.width))×\(Int(image.extent.height))）")
}

// 1. 去背
let mask = VNGenerateForegroundInstanceMaskRequest()
try handler.perform([mask])
guard let obs = mask.results?.first else { print("找不到人物，沒辦法去背"); exit(1) }
let buffer = try obs.generateMaskedImage(ofInstances: obs.allInstances, from: handler, croppedToInstancesExtent: true)
let cut = CIImage(cvPixelBuffer: buffer)
save(cut, "\(id).png")

// 2. 頭像：以臉為中心、臉寬的 2.4 倍裁正方形（含頭髮），從去背後的圖裁
let faces = VNDetectFaceRectanglesRequest()
let cutHandler = VNImageRequestHandler(ciImage: cut)
try cutHandler.perform([faces])
guard let face = faces.results?.max(by: { $0.boundingBox.width < $1.boundingBox.width }) else {
    print("找不到臉，只做了立繪"); exit(0)
}
let W = cut.extent.width, H = cut.extent.height
let fb = face.boundingBox
let side = min(max(fb.width * W, fb.height * H) * 2.4, min(W, H))
let cx = (fb.midX * W) + cut.extent.minX, cy = (fb.midY * H) + cut.extent.minY + side * 0.06
var rect = CGRect(x: cx - side / 2, y: cy - side / 2, width: side, height: side)
rect.origin.x = max(cut.extent.minX, min(rect.origin.x, cut.extent.maxX - side))
rect.origin.y = max(cut.extent.minY, min(rect.origin.y, cut.extent.maxY - side))
let crop = cut.cropped(to: rect).transformed(by: CGAffineTransform(translationX: -rect.minX, y: -rect.minY))
let scale = min(1, 256 / side)
save(crop.transformed(by: CGAffineTransform(scaleX: scale, y: scale)), "\(id)-face.png")
